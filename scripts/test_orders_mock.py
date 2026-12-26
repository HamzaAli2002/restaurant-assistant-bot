"""Offline test for Phase 03 ordering (no Gemini / MongoDB / server): python scripts/test_orders_mock.py   (needs: pip install httpx)"""
import json, os, sys, types as T
os.environ.update(GEMINI_API_KEY="x", MONGO_URI="mongodb://localhost:1/?serverSelectionTimeoutMS=100", MONGO_DB="t")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient
from app import config, main, orders as O
from app.services import llm, rag


class Col:  # chhota in-memory MongoDB
    def __init__(s): s.d = {}
    @staticmethod
    def match(doc, f):
        for k, v in f.items():
            if isinstance(v, dict) and "$in" in v:
                if doc.get(k) not in v["$in"]: return False
            elif doc.get(k) != v: return False
        return True
    def find(s, f=None, proj=None): return [x for x in list(s.d.values()) if s.match(x, f or {})]
    def find_one(s, f, proj=None): return next(iter(s.find(f)), None)
    def insert_one(s, doc): s.d[doc["_id"]] = doc
    def replace_one(s, f, doc): s.d[f["_id"]] = doc
    def delete_one(s, f): s.d.pop(f["_id"], None)
    def count_documents(s, f): return len(s.find(f))
    def update_one(s, f, upd, upsert=False):
        d = s.d.setdefault(f["_id"], {"_id": f["_id"], "messages": []})
        p = upd["$push"]["messages"]; d["messages"] = (d["messages"] + p["$each"])[p["$slice"]:]; d.update(upd["$set"])
    def aggregate(s, p): return []

class DB(dict):
    def __missing__(s, k): s[k] = Col(); return s[k]

def item(mid, title, price, variants=None, status="Active", branches=("PECHS", "Gulshan-e-Iqbal"), mp=None, window="All day", aliases=()):
    return {"_id": f"menu_item:{mid}", "doc_type": "menu_item", "title": title, "metadata": {
        "menu_id": mid, "price_pkr": price, "status": status, "orderable_branches": list(branches), "service_window": window,
        "aliases": list(aliases), "max_portions": mp or {}, "variants": variants or [{"name": "Regular / Standard", "price": price, "approved": True}]}}

db, docs = DB(), Col()
for d in [item("M1", "Chicken Biryani", 420, aliases=["chikkan biryani"]), item("M2", "Beef Biryani", 520),
          item("M3", "Chicken Karahi", 1750, variants=[{"name": "Half", "price": 1750, "approved": True}, {"name": "Full", "price": 3150, "approved": False}]),
          item("M4", "Zinger Burger", 690), item("M5", "Veggie Pizza", 1150, status="Draft - Recipe Needed", branches=()),
          item("M6", "Mutton Karahi", 2950, mp={"PECHS": 3.0}), item("M7", "Gulshan Special", 300, branches=("Gulshan-e-Iqbal",)),
          item("M8", "Anda Paratha", 250, window="06:00\u201312:00 (demo)")]:
    docs.insert_one(d)
docs.insert_one({"_id": "info:policy", "metadata": {"delivery_areas": {"PECHS": ["pechs", "tariq road"], "Gulshan-e-Iqbal": ["gulshan", "johar"]}}})
config.orders = O.OrderSystem(db, docs); config.col = docs; config.conv = db["conversations"]; llm.embed_query = lambda t: [0.0] * 768
orders = config.orders

SC = {}  # customer message -> {"u": understand json, "p": plan actions}
class R:
    def __init__(s, t): s.text = t
def gen(model, contents, config=None):
    if isinstance(contents, str) and "JSON:" in contents:
        q = contents.rsplit("Customer:", 1)[1].split("\n")[0].strip()
        s = SC[q]
        if "CURRENT ORDER" in contents: return R(json.dumps({"actions": s.get("p", [])}))
        return R(json.dumps({"intent": s["i"], "language": s.get("lang", "english"), "standalone_query": q, "entities": s.get("e", {})}))
    if isinstance(contents, str): return R("x")
    return R("LEAD")
config.gen = T.SimpleNamespace(models=T.SimpleNamespace(generate_content=gen))
c = TestClient(main.app)

def say(q, i, p=None, e=None, user="ali", sid="s1", lang="english"):
    SC[q] = {"i": i, "p": p or [], "e": e or {}, "lang": lang}
    r = c.post("/ask", json={"question": q, "user_id": user, "session_id": sid}); assert r.status_code == 200, r.text
    return r.json()["answer"]
def A(tool, **args): return {"tool": tool, "args": args}
def draft(user="ali", sid="s1"): return orders.get_draft(user, sid)

# ---- 1. takeaway flow: items -> details -> summary -> confirm
a = say("2 chikkan biryani", "order_request", [A("add_item", name="chikkan biryani", qty=2)])
assert "2 x Chicken Biryani: PKR 840" in a and "LEAD" in a, a
a = say("takeaway at pechs, Ali, 0300-1234567, 8pm", "order_request",
        [A("set_order_type", type="takeaway"), A("set_branch", branch="pechs"), A("set_details", name="Ali", phone="0300-1234567", time="8pm")])
assert "Total: PKR 840" in a and "Payment: pay at the counter" in a and draft()["confirm_ready"], a
a = say("yes confirm", "order_request", [A("confirm_order")])
oid = [o for o in orders.list_orders("ali", "s1")][0]["_id"]
assert oid in a and "confirmed" in a and orders.orders.find_one({"_id": oid})["status"] == "in_kitchen"
tk = orders.tickets.find_one({"order_id": oid}); assert tk["status"] == "new" and tk["branch"] == "PECHS" and tk["items"][0]["qty"] == 2
assert draft() is None
print("1 takeaway flow + kitchen ticket OK")

# ---- 2. confirm guard: same-turn confirm without review is rejected
say("all in one", "order_request", [A("add_item", name="zinger burger", qty=1), A("set_order_type", type="takeaway"), A("set_branch", branch="PECHS"),
    A("set_details", name="Sara", phone="03211234567", time="9pm"), A("confirm_order")], sid="s2")
assert draft(sid="s2") and draft(sid="s2")["status"] == "draft" and draft(sid="s2")["confirm_ready"], "must stay draft"
assert not orders.tickets.find_one({"order_id": draft(sid="s2")["_id"]})
say("add a burger and yes", "order_request", [A("add_item", name="zinger burger"), A("confirm_order")], sid="s2")
assert draft(sid="s2")["status"] == "draft" and draft(sid="s2")["items"][0]["qty"] == 2, "modification resets confirm"
print("2 confirm guard OK")

# ---- 3. delivery flow + validations + fee rules
say("1 zinger", "order_request", [A("add_item", name="zinger burger")], sid="s3")
orders.apply("ali", "s3", [A("set_order_type", type="delivery")])
_, r = orders.apply("ali", "s3", [A("set_details", phone="12345")]); assert not r[0]["ok"] and "phone" in r[0]["message"]
_, r = orders.apply("ali", "s3", [A("set_details", address="House 5, Clifton Block 4, Karachi")]); assert not r[0]["ok"] and "delivery area" in r[0]["message"]
_, r = orders.apply("ali", "s3", [A("set_details", address="House 12, Tariq Road, Karachi", name="Ali", phone="+92 300 1234567")])
assert r[0]["ok"] and draft(sid="s3")["branch"] == "PECHS" and draft(sid="s3")["details"]["phone"] == "03001234567", "branch inferred from address"
assert orders.totals(draft(sid="s3")) == {"subtotal": 690, "delivery_fee": 150, "total": 840}
say("review", "order_request", [A("show_order")], sid="s3")
a = say("yes", "order_request", [A("confirm_order")], sid="s3")
assert "Minimum delivery order" not in a  # fake LLM lead; check order state instead
assert draft(sid="s3") and draft(sid="s3")["status"] == "draft", "below minimum (800) must not confirm"
orders.apply("ali", "s3", [A("add_item", name="zinger burger", qty=3)])
assert orders.totals(draft(sid="s3")) == {"subtotal": 2760, "delivery_fee": 0, "total": 2760}, "free delivery above 2500"
say("show", "order_request", [A("show_order")], sid="s3")
a = say("yes please", "order_request", [A("confirm_order")], sid="s3")
o3 = orders.list_orders("ali", "s3")[0]; assert o3["status"] == "in_kitchen" and o3["payment_method"] == "cash_on_delivery" and "Estimated time" in a
print("3 delivery flow, validation, fees, COD OK")

# ---- 4. dining flow
say("table", "order_request", [A("add_item", name="chicken biryani"), A("set_order_type", type="dining"), A("set_branch", branch="gulshan")], sid="s4")
_, r = orders.apply("ali", "s4", [A("set_details", party_size=20)]); assert not r[0]["ok"] and "1 to 12" in r[0]["message"]
a = say("4 people, Bilal, 7:30pm", "order_request", [A("set_details", name="Bilal", party_size=4, time="7:30pm")], sid="s4")
assert "People: 4" in a and "Payment: pay at the counter" in a and orders.missing(draft(sid="s4")) == []
print("4 dining flow OK")

# ---- 5. menu validation: variants, ambiguity, drafts, stock, branch, window
def add(name, **kw): _, r = orders.apply("ali", "v", [A("add_item", name=name, **kw)]); return r[0]
r = add("chicken karahi", variant="full"); assert not r["ok"] and "Half" in r["message"], r
r = add("chicken karahi"); assert r["ok"] and "Half" in r["message"] and "1750" in r["message"], r
assert "several items" in add("karahi")["message"], "karahi is ambiguous (chicken/mutton)"
assert not add("biryani")["ok"] and "several items" in add("biryani")["message"]
assert not add("veggie pizza")["ok"] and "not available to order" in add("veggie pizza")["message"]
assert "couldn't find" in add("sushi")["message"]
assert not add("mutton karahi", qty=5)["ok"] and "Only 3" in add("mutton karahi", qty=5)["message"]
assert add("mutton karahi", qty=3)["ok"]
orders.apply("ali", "v", [A("set_branch", branch="Gulshan-e-Iqbal")])
assert add("gulshan special")["ok"]
_, rr = orders.apply("ali", "v", [A("set_branch", branch="PECHS")]); assert not rr[0]["ok"] and "not available at PECHS" in rr[0]["message"]
assert O.in_window("All day") and O.in_window("06:00\u201312:00 (demo)") == (6 <= O.datetime.now(O.PKT).hour < 12)
print("5 variants, ambiguity, draft items, stock, branch limits OK")

# ---- 6. session <-> order mapping + user isolation
ids = {o["session_id"]: o["_id"] for o in orders.list_orders("ali")}
assert {"s1", "s2", "s3", "s4", "v"} <= set(ids) and len(set(ids.values())) == len(ids), "one order per session"
lst = c.get("/orders", params={"user_id": "ali", "session_id": "s1"}).json(); assert [x["order_id"] for x in lst] == [oid]
say("my order status", "order_status", user="bob", sid="b1"); assert say("status of " + oid, "order_status", e={"order_id": oid}, user="bob", sid="b1").startswith("I couldn't find")
print("6 session<->order mapping, per-user privacy OK")

# ---- 7. status + kitchen flow
a = say("where is my order " + oid, "order_status", e={"order_id": oid}); assert "received by the kitchen" in a, a
assert [t["_id"] for t in c.get("/kitchen/tickets", params={"branch": "pechs", "status": "new"}).json() if t["order_id"] == oid]
assert c.post(f"/kitchen/tickets/{tk['_id']}/status", json={"status": "ready"}).status_code == 400, "can't skip preparing"
assert c.post(f"/kitchen/tickets/{tk['_id']}/status", json={"status": "preparing"}).status_code == 200
assert "being prepared" in say("status?", "order_status", e={"order_id": oid})
c.post(f"/kitchen/tickets/{tk['_id']}/status", json={"status": "ready"})
assert "ready for pickup" in say("status again", "order_status", e={"order_id": oid})
os.environ["STAFF_KEY"] = "k"; assert c.get("/kitchen/tickets").status_code == 401; del os.environ["STAFF_KEY"]
print("7 order status + kitchen workflow + staff key OK")

# ---- 8. cancel rules
_, r = orders.apply("ali", "s3", [A("cancel_order", order_id=o3["_id"])]); assert r[0]["ok"] and orders.orders.find_one({"_id": o3["_id"]})["status"] == "cancelled"
assert orders.tickets.find_one({"order_id": o3["_id"]})["status"] == "cancelled"
_, r = orders.apply("ali", "s1", [A("cancel_order", order_id=oid)]); assert not r[0]["ok"] and "can't be cancelled" in r[0]["message"], "already ready"
print("8 cancel rules OK")

# ---- 9. complaint
a = say("food was cold", "complaint", e={"complaint_category": "food_quality"}, user="ali", sid="s9")
cp = [x for x in orders.complaints.find({"user_id": "ali"})][0]
assert cp["category"] == "food_quality" and cp["order_id"] and cp["status"] == "open" and a == "LEAD"
print("9 complaint logged + linked to latest order OK")

# ---- 10. payment / restaurant info stay information-only (RAG path); order intent no longer canned
rag.vsearch = lambda q, k, doc_type=None, candidates=150: [{"_id": "info:INF011", "title": "Payment", "text": "COD", "score": .9}]
assert say("how can i pay", "payment", user="bob", sid="b2") == "LEAD"
print("10 info intents OK")
print("\nALL PHASE 03 TESTS PASSED")
