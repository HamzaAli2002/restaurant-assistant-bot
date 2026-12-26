"""
Order backend (Phase 03): orders <-> sessions, order tools, delivery/dining/takeaway flows,
kitchen tickets, order status and complaints.

Is file m LLM nahi hai: LLM sirf "actions" propose karta hai, validation/prices/status yahin code se hote hain.
"""
import difflib
import re
import uuid
from datetime import datetime, timedelta, timezone

PKT = timezone(timedelta(hours=5))  # Pakistan (no DST)
BRANCHES = ["PECHS", "Gulshan-e-Iqbal"]
ORDER_TYPES = ("delivery", "dining", "takeaway")
MODIFYING = {"add_item", "remove_item", "set_order_type", "set_branch", "set_details"}
TOOLS = MODIFYING | {"show_order", "confirm_order", "cancel_order"}
KITCHEN_FLOW = {"new": {"preparing", "cancelled"}, "preparing": {"ready"}, "ready": {"completed"}}
CANCELLABLE = {"draft", "confirmed", "in_kitchen"}  # kitchen ne prepare shuru kiya to cancel nahi
COMPLAINT_CATEGORIES = {"food_quality", "delivery", "service", "billing", "other"}
DEFAULT_POLICY = {"delivery_fee_pkr": 150, "free_delivery_above_pkr": 2500, "min_delivery_order_pkr": 800,
                  "max_party_size": 12, "delivery_eta": "40-50 minutes", "takeaway_eta": "25-35 minutes",
                  "delivery_areas": {"PECHS": ["pechs"], "Gulshan-e-Iqbal": ["gulshan"]}}

FIELD_LABELS = {
    "items": "at least one item", "order_type": "delivery, dining or takeaway", "branch": "branch (PECHS or Gulshan-e-Iqbal)",
    "name": "name", "phone": "phone number", "address": "delivery address", "time": "pickup/arrival time",
    "party_size": "number of people",
}
REQUIRED = {"delivery": ["branch", "name", "phone", "address"],
            "takeaway": ["branch", "name", "phone", "time"],
            "dining": ["branch", "name", "party_size", "time"]}

STATUS_LABEL = {
    "english": {"draft": "not confirmed yet (still a draft)", "confirmed": "confirmed", "in_kitchen": "received by the kitchen",
                "preparing": "being prepared", "out_for_delivery": "out for delivery", "ready_for_pickup": "ready for pickup",
                "ready_to_serve": "ready, being served to your table", "completed": "completed", "cancelled": "cancelled"},
    "roman_urdu": {"draft": "abhi confirm nahi hua (draft)", "confirmed": "confirm ho gaya", "in_kitchen": "kitchen ko mil gaya",
                   "preparing": "tayyar ho raha hai", "out_for_delivery": "delivery ke liye nikal chuka hai",
                   "ready_for_pickup": "pickup ke liye tayyar hai", "ready_to_serve": "tayyar hai, table pe serve ho raha hai",
                   "completed": "mukammal ho gaya", "cancelled": "cancel ho gaya"},
}


def now():
    return datetime.now(timezone.utc)


def err(msg, **kw):
    return {"ok": False, "message": msg, **kw}


def ok(msg, **kw):
    return {"ok": True, "message": msg, **kw}


def norm_phone(s):
    d = re.sub(r"[\s\-()]", "", str(s or ""))
    m = re.fullmatch(r"(?:\+92|0092|92|0)?(3\d{9})", d)
    return "0" + m.group(1) if m else None


def norm_branch(s):
    s = str(s or "").lower()
    if "pechs" in s:
        return "PECHS"
    if "gulshan" in s:
        return "Gulshan-e-Iqbal"
    return None


def in_window(window):
    """'06:00-12:00 (demo)' jaisi service window Karachi time se check karo; 'All day' = hamesha."""
    m = re.search(r"(\d{1,2}):(\d{2})\s*[\u2013\-]\s*(\d{1,2}):(\d{2})", window or "")
    if not m:
        return True
    h1, m1, h2, m2 = map(int, m.groups())
    t = datetime.now(PKT)
    return h1 * 60 + m1 <= t.hour * 60 + t.minute < h2 * 60 + m2


class OrderSystem:
    def __init__(self, db, docs_col):
        self.orders, self.tickets, self.complaints = db["orders"], db["kitchen_tickets"], db["complaints"]
        self.docs = docs_col
        self._menu, self._menu_at, self._policy = None, None, None

    # ------------------------------------------------------------ menu + policy
    def menu(self):
        if self._menu is None or (now() - self._menu_at).total_seconds() > 600:
            self._menu = [{"title": d["title"], "metadata": d.get("metadata", {})}
                          for d in self.docs.find({"doc_type": "menu_item"}, {"title": 1, "metadata": 1})]
            self._menu_at = now()
        return self._menu

    def policy(self):
        if self._policy is None:
            d = self.docs.find_one({"_id": "info:policy"}) or {}
            self._policy = {**DEFAULT_POLICY, **(d.get("metadata") or {})}
        return self._policy

    def find_item(self, name):
        """Customer ke diye naam (typo / Roman Urdu alias) se menu item dhoondo. -> (item, error)"""
        q = re.sub(r"\s+", " ", str(name).lower().strip())
        scored = []
        for it in self.menu():
            names = [it["title"].lower()] + list(it["metadata"].get("aliases") or [])
            best = 0.0
            for n in names:
                if q == n:
                    s = 1.0
                elif q and all(t in n.split() for t in q.split()):
                    s = 0.92
                else:
                    s = difflib.SequenceMatcher(None, q, n).ratio()
                best = max(best, s)
            scored.append((best, it))
        scored.sort(key=lambda x: -x[0])
        if not scored or scored[0][0] < 0.6:
            sug = [it["title"] for s, it in scored[:3] if s > 0.4]
            return None, f"I couldn't find '{name}' on the menu." + (f" Did you mean: {', '.join(sug)}?" if sug else "")
        top = [it for s, it in scored if s >= max(0.9, scored[0][0] - 0.01)]
        if scored[0][0] < 1.0 and len(top) > 1:
            return None, f"'{name}' matches several items: {', '.join(i['title'] for i in top[:4])}. Which one?"
        return scored[0][1], None

    # ------------------------------------------------------------ orders <-> session
    def get_draft(self, uid, sid):
        return self.orders.find_one({"user_id": uid, "session_id": sid, "status": "draft"})

    def new_draft(self, uid, sid):
        o = {"_id": "UT-" + uuid.uuid4().hex[:6].upper(), "user_id": uid, "session_id": sid, "status": "draft",
             "order_type": None, "branch": None, "items": [], "details": {}, "confirm_ready": False,
             "created_at": now(), "updated_at": now(), "history": [{"status": "draft", "at": now()}]}
        self.orders.insert_one(o)
        return o

    def save(self, o):
        o["updated_at"] = now()
        self.orders.replace_one({"_id": o["_id"]}, o)

    def list_orders(self, uid, sid=None):
        f = {"user_id": uid, **({"session_id": sid} if sid else {})}
        return sorted(self.orders.find(f), key=lambda o: o["created_at"], reverse=True)

    def latest_order(self, uid, order_id=None):
        if order_id:
            o = self.orders.find_one({"_id": str(order_id).upper()})
            return o if o and o["user_id"] == uid else None  # sirf apna order
        lst = self.list_orders(uid)
        return lst[0] if lst else None

    # ------------------------------------------------------------ totals / missing
    def totals(self, o):
        p = self.policy()
        sub = sum(i["qty"] * i["unit_price"] for i in o["items"])
        fee = 0
        if o["order_type"] == "delivery" and sub:
            fee = 0 if sub >= p["free_delivery_above_pkr"] else p["delivery_fee_pkr"]
        return {"subtotal": sub, "delivery_fee": fee, "total": sub + fee}

    def missing(self, o):
        m = []
        if not o["items"]:
            m.append("items")
        if not o["order_type"]:
            m.append("order_type")
            return m
        d = {**o["details"], "branch": o["branch"]}
        m += [f for f in REQUIRED[o["order_type"]] if not d.get(f)]
        return m

    def missing_labels(self, o):
        return [FIELD_LABELS[f] for f in self.missing(o)]

    def finalize(self, o, results):
        """Turn ke baad: order mukammal ho to summary dikhai jayegi => confirm_ready = True."""
        if not o or o["status"] != "draft":
            return {"complete": False}
        complete = not self.missing(o)
        confirmed_now = any(r["tool"] == "confirm_order" and r["ok"] for r in results)
        if complete and not confirmed_now and not o.get("confirm_ready"):
            o["confirm_ready"] = True
            self.save(o)
        return {"complete": complete}

    # ------------------------------------------------------------ tools
    def apply(self, uid, sid, actions):
        order, results = self.get_draft(uid, sid), []
        ctx = {"ready_at_start": bool(order and order.get("confirm_ready")), "modified": False}
        for a in (actions or [])[:8]:
            tool, args = (a or {}).get("tool"), (a or {}).get("args") or {}
            if tool not in TOOLS:
                results.append({"tool": str(tool), **err("Unknown action")})
                continue
            if tool in MODIFYING and order is None:
                order = self.new_draft(uid, sid)
            if tool in ("remove_item", "show_order", "confirm_order") and order is None:
                results.append({"tool": tool, **err("There is no active order yet.")})
                continue
            try:
                r = getattr(self, "t_" + tool)(order, args, ctx, uid, sid)
            except Exception as e:  # LLM ne ghalat args diye
                r = err(f"Could not do that ({type(e).__name__}).")
            results.append({"tool": tool, **r})
            if tool in MODIFYING and r["ok"]:
                ctx["modified"] = True
                order["confirm_ready"] = False
            if r.get("terminal"):
                break
        if order is not None:
            self.save(order)
        return order, results

    def t_add_item(self, o, args, ctx, uid, sid):
        qty = int(args.get("qty") or 1)
        if not 1 <= qty <= 20:
            return err("Quantity must be between 1 and 20.")
        item, problem = self.find_item(args.get("name", ""))
        if problem:
            return err(problem)
        meta, title = item["metadata"], item["title"]
        if meta.get("status") != "Active" or not meta.get("orderable_branches"):
            return err(f"{title} is not available to order right now.")
        if not in_window(meta.get("service_window")):
            return err(f"{title} is only served during {meta.get('service_window')}.")
        if o["branch"] and o["branch"] not in meta["orderable_branches"]:
            return err(f"{title} is not available at {o['branch']}.")
        vname, price, problem = self.pick_variant(meta, args.get("variant"))
        if problem:
            return err(f"{title}: {problem}")
        # stock check (item-level)
        mp = meta.get("max_portions") or {}
        branches = [o["branch"]] if o["branch"] else meta["orderable_branches"]
        limits = [mp[b] for b in branches if b in mp]
        have = sum(i["qty"] for i in o["items"] if i["menu_id"] == meta["menu_id"])
        if limits and have + qty > min(limits):
            return err(f"Only {int(min(limits))} portions of {title} are available.")
        line = next((i for i in o["items"] if i["menu_id"] == meta["menu_id"] and i["variant"] == vname), None)
        if line:
            line["qty"] += qty
        else:
            o["items"].append({"menu_id": meta["menu_id"], "name": title, "variant": vname, "qty": qty,
                               "unit_price": price, "notes": (args.get("notes") or "")[:120]})
        return ok(f"Added {qty} x {title}{' (' + vname + ')' if vname else ''} at PKR {price} each.")

    @staticmethod
    def pick_variant(meta, wanted):
        vs = meta.get("variants") or []
        approved = [v for v in vs if v.get("approved")]
        if not vs:
            return None, meta.get("price_pkr"), None
        if wanted:
            w = str(wanted).lower()
            hit = next((v for v in vs if w in v["name"].lower()), None)
            if hit and not hit["approved"]:
                opts = ", ".join(f"{v['name']} (PKR {v['price']})" for v in approved)
                return None, None, f"the {hit['name']} size is not available to order yet." + (f" Available: {opts}." if opts else "")
            if hit:
                return (None if "standard" in hit["name"].lower() else hit["name"]), hit["price"], None
            return None, None, "I don't recognise that size."
        if len(approved) == 1:
            v = approved[0]
            return (None if "standard" in v["name"].lower() else v["name"]), v["price"], None
        if not approved:
            return None, None, "no size is available to order yet."
        return None, None, "which size? " + ", ".join(f"{v['name']} (PKR {v['price']})" for v in approved)

    def t_remove_item(self, o, args, ctx, uid, sid):
        q = str(args.get("name", "")).lower()
        names = [i["name"].lower() for i in o["items"]]
        hit = next((i for i in o["items"] if q and (q in i["name"].lower() or i["name"].lower() in q)), None)
        if not hit:
            close = difflib.get_close_matches(q, names, n=1, cutoff=0.5)
            hit = next((i for i in o["items"] if close and i["name"].lower() == close[0]), None)
        if not hit:
            return err("That item is not in the order.")
        qty = args.get("qty")
        if qty and int(qty) < hit["qty"]:
            hit["qty"] -= int(qty)
            return ok(f"Removed {int(qty)} x {hit['name']}.")
        o["items"].remove(hit)
        return ok(f"Removed {hit['name']} from the order.")

    def t_set_order_type(self, o, args, ctx, uid, sid):
        t = str(args.get("type", "")).lower()
        if t not in ORDER_TYPES:
            return err("Order type must be delivery, dining or takeaway.")
        o["order_type"] = t
        return ok(f"Order type set to {t}.")

    def t_set_branch(self, o, args, ctx, uid, sid):
        b = norm_branch(args.get("branch"))
        if not b:
            return err("Branch must be PECHS or Gulshan-e-Iqbal.")
        menu = {i["metadata"].get("menu_id"): i for i in self.menu()}
        for line in o["items"]:
            meta = menu.get(line["menu_id"], {}).get("metadata", {})
            if b not in (meta.get("orderable_branches") or []):
                return err(f"{line['name']} is not available at {b}.")
            lim = (meta.get("max_portions") or {}).get(b)
            if lim is not None and line["qty"] > lim:
                return err(f"Only {int(lim)} portions of {line['name']} are available at {b}.")
        o["branch"] = b
        return ok(f"Branch set to {b}.")

    def delivery_branch(self, address):
        a = address.lower()
        return [b for b, toks in self.policy()["delivery_areas"].items() if any(t in a for t in toks)]

    def t_set_details(self, o, args, ctx, uid, sid):
        d, done = o["details"], []
        if args.get("name"):
            n = str(args["name"]).strip()
            if not 2 <= len(n) <= 40:
                return err("Please give a valid name.")
            d["name"] = n
            done.append("name")
        if args.get("phone"):
            p = norm_phone(args["phone"])
            if not p:
                return err("That phone number doesn't look valid. Use a Pakistani mobile number like 0300 1234567.")
            d["phone"] = p
            done.append("phone")
        if args.get("party_size") not in (None, ""):
            n = int(args["party_size"])
            mx = self.policy()["max_party_size"]
            if not 1 <= n <= mx:
                return err(f"We can note parties of 1 to {mx} people. For bigger groups please call the branch.")
            d["party_size"] = n
            done.append("party size")
        if args.get("time"):
            t = str(args["time"]).strip()
            if not 1 <= len(t) <= 40:
                return err("Please give a valid time.")
            d["time"] = t
            done.append("time")
        if args.get("address"):
            a = str(args["address"]).strip()
            if len(a) < 10:
                return err("Please share a fuller address (house/street/area).")
            match = self.delivery_branch(a)
            if o["order_type"] in (None, "delivery"):
                if o["branch"] and o["branch"] not in match:
                    areas = ", ".join(self.policy()["delivery_areas"][o["branch"]])
                    return err(f"That address is outside {o['branch']}'s delivery area (we deliver to: {areas}).")
                if not o["branch"]:
                    if len(match) == 1:
                        o["branch"] = match[0]
                        done.append(f"branch ({match[0]})")
                    elif not match:
                        return err("We couldn't match that address to a delivery area. We deliver around PECHS and Gulshan-e-Iqbal.")
            d["address"] = a
            done.append("address")
        return ok("Saved " + ", ".join(done) + ".") if done else err("Nothing to save.")

    def t_show_order(self, o, args, ctx, uid, sid):
        return ok("Showing the order summary.") if o["items"] else err("The order is empty.")

    def t_confirm_order(self, o, args, ctx, uid, sid):
        if o["status"] != "draft":
            return err("This order is already confirmed.")
        miss = self.missing_labels(o)
        if miss:
            return err("Still missing: " + ", ".join(miss) + ".")
        if o["order_type"] == "delivery":
            sub, mn = self.totals(o)["subtotal"], self.policy()["min_delivery_order_pkr"]
            if sub < mn:
                return err(f"Minimum delivery order is PKR {mn} (current items: PKR {sub}).")
        if not ctx["ready_at_start"] or ctx["modified"]:
            return err("The customer has not reviewed the final summary yet. Show the summary and ask them to confirm.")
        o["status"] = "in_kitchen"
        o["confirm_ready"] = False
        o["payment_method"] = "cash_on_delivery" if o["order_type"] == "delivery" else "pay_at_counter"
        o["totals"] = self.totals(o)
        o["confirmed_at"] = now()
        o["history"] += [{"status": "confirmed", "at": now()}, {"status": "in_kitchen", "at": now()}]
        self.tickets.insert_one({
            "_id": "KT-" + o["_id"][3:], "order_id": o["_id"], "branch": o["branch"], "order_type": o["order_type"],
            "items": [{"name": i["name"], "variant": i["variant"], "qty": i["qty"], "notes": i["notes"]} for i in o["items"]],
            "customer": {k: o["details"].get(k) for k in ("name", "phone", "party_size", "time", "address")},
            "status": "new", "created_at": now(), "updated_at": now()})
        return ok("Order confirmed and sent to the kitchen.", terminal=True, order_id=o["_id"])

    def t_cancel_order(self, o, args, ctx, uid, sid):
        target = o
        if args.get("order_id") or o is None or o["status"] != "draft":
            target = self.latest_order(uid, args.get("order_id"))
        if not target:
            return err("There is no order to cancel.")
        if target["status"] not in CANCELLABLE:
            return err(f"Order {target['_id']} can't be cancelled now (status: {target['status']}). Please call the branch.")
        target["status"] = "cancelled"
        target["history"].append({"status": "cancelled", "at": now()})
        tk = self.tickets.find_one({"order_id": target["_id"]})
        if tk:
            tk["status"], tk["updated_at"] = "cancelled", now()
            self.tickets.replace_one({"_id": tk["_id"]}, tk)
        self.save(target)
        return ok(f"Order {target['_id']} cancelled.", terminal=True, order_id=target["_id"])

    # ------------------------------------------------------------ kitchen
    def list_tickets(self, branch=None, status=None):
        f = {k: v for k, v in (("branch", norm_branch(branch) if branch else None), ("status", status)) if v}
        return sorted(self.tickets.find(f), key=lambda t: t["created_at"])

    def advance_ticket(self, ticket_id, new_status):
        t = self.tickets.find_one({"_id": ticket_id})
        if not t:
            return None, "Ticket not found."
        if new_status not in KITCHEN_FLOW.get(t["status"], set()):
            return None, f"Can't move a '{t['status']}' ticket to '{new_status}'."
        t["status"], t["updated_at"] = new_status, now()
        self.tickets.replace_one({"_id": t["_id"]}, t)
        o = self.orders.find_one({"_id": t["order_id"]})
        ready = {"delivery": "out_for_delivery", "takeaway": "ready_for_pickup", "dining": "ready_to_serve"}[t["order_type"]]
        o["status"] = {"preparing": "preparing", "ready": ready, "completed": "completed", "cancelled": "cancelled"}[new_status]
        o["history"].append({"status": o["status"], "at": now()})
        self.save(o)
        return t, None

    # ------------------------------------------------------------ complaints
    def file_complaint(self, uid, sid, category, text, summary, order_id=None):
        cat = category if category in COMPLAINT_CATEGORIES else "other"
        linked, auto = None, False
        if order_id:
            o = self.latest_order(uid, order_id)
            linked = o["_id"] if o else None
        if not linked:
            o = next((x for x in self.list_orders(uid) if x["status"] != "draft"), None)
            linked, auto = (o["_id"], True) if o else (None, False)
        c = {"_id": "CMP-" + uuid.uuid4().hex[:6].upper(), "user_id": uid, "session_id": sid, "category": cat,
             "text": text[:500], "summary": (summary or text)[:200], "order_id": linked, "order_linked_automatically": auto,
             "status": "open", "created_at": now()}
        self.complaints.insert_one(c)
        return {"complaint_id": c["_id"], "category": cat, "linked_order_id": linked, "response_time": "24 hours"}

    # ------------------------------------------------------------ deterministic text (exact numbers, no LLM)
    def summary_text(self, o, lang="english"):
        ur = lang != "english"
        t = self.totals(o)
        lines = [f"- {i['qty']} x {i['name']}{' (' + i['variant'] + ')' if i['variant'] else ''}: PKR {i['qty'] * i['unit_price']}"
                 + (f" [{i['notes']}]" if i["notes"] else "") for i in o["items"]]
        head = "Aapka order" if ur else "Your order"
        out = [f"{head} ({o['_id']})", *lines, f"Subtotal: PKR {t['subtotal']}"]
        if o["order_type"] == "delivery":
            out.append(f"Delivery fee: PKR {t['delivery_fee']}" if t["delivery_fee"] else "Delivery fee: free")
        out.append(f"Total: PKR {t['total']}")
        meta = []
        if o["order_type"]:
            meta.append(o["order_type"].capitalize())
        if o["branch"]:
            meta.append(o["branch"])
        d = o["details"]
        for k, lab in (("name", "Name"), ("phone", "Phone"), ("address", "Address"), ("party_size", "People"), ("time", "Time")):
            if d.get(k):
                meta.append(f"{lab}: {d[k]}")
        if o["order_type"]:
            meta.append("Payment: " + ("cash on delivery" if o["order_type"] == "delivery" else "pay at the counter"))
        return "\n".join(out + ["", " | ".join(meta)] if meta else out)

    def confirmed_text(self, o, lang="english"):
        t, p = o["totals"], self.policy()
        eta = p["delivery_eta"] if o["order_type"] == "delivery" else p["takeaway_eta"] if o["order_type"] == "takeaway" else None
        pay = "cash on delivery" if o["order_type"] == "delivery" else "pay at the counter"
        if lang == "english":
            s = f"Done! Your order {o['_id']} is confirmed and sent to the kitchen. Total: PKR {t['total']} ({pay})."
            if eta:
                s += f" Estimated time: about {eta}."
            return s + f" You can ask me for its status anytime with the order id {o['_id']}."
        pay_ur = "delivery par cash" if o["order_type"] == "delivery" else "counter par payment"
        s = f"Ho gaya! Aapka order {o['_id']} confirm ho gaya aur kitchen ko bhej diya gaya hai. Total: PKR {t['total']} ({pay_ur})."
        if eta:
            s += f" Andaza: taqreeban {eta}."
        return s + f" Status poochne ke liye order id {o['_id']} use karein."

    def status_text(self, o, lang="english"):
        lab = STATUS_LABEL["english" if lang == "english" else "roman_urdu"].get(o["status"], o["status"])
        t = o.get("totals") or self.totals(o)
        if lang == "english":
            return (f"Order {o['_id']} ({o['order_type'] or 'no type yet'}"
                    f"{', ' + o['branch'] if o['branch'] else ''}): {lab}. Total PKR {t['total']}.")
        return (f"Order {o['_id']} ({o['order_type'] or 'type set nahi'}"
                f"{', ' + o['branch'] if o['branch'] else ''}): {lab}. Total PKR {t['total']}.")
