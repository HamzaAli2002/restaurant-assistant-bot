"""
Step 2: JSON -> text chunks -> Gemini embeddings -> MongoDB Atlas (+ vector index)

Usage:
    python scripts/embed_to_mongo.py --dry-run   # sirf chunks banao/print karo (API/DB use nahi hota)
    python scripts/embed_to_mongo.py             # embed + upsert (sirf naya/changed data re-embed hota hai)
    python scripts/embed_to_mongo.py --reset     # collection khali karke sab dobara
"""
import argparse
import hashlib
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np
from dotenv import load_dotenv

load_dotenv()

JSON_DIR = "data/json"
COLLECTION = "documents"
INDEX_NAME = "vector_index"
EMBED_MODEL = "gemini-embedding-001"
DIMS = 768
BATCH = 50


# ----------------------------------------------------------------- helpers
def load_sheets():
    """Saari JSON files ki sheets ek dict m: {sheet_name: rows}. (Dashboard/START_HERE alag)"""
    sheets, notes = {}, []
    for fn in sorted(os.listdir(JSON_DIR)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(JSON_DIR, fn), encoding="utf-8") as f:
            data = json.load(f)
        for name, rows in data.items():
            if name == "START_HERE":
                notes += rows
            elif name != "Dashboard":
                sheets[name] = rows
    return sheets, notes


def n(v):
    """Number ko saaf dikhao (42.690000001 -> 42.69)."""
    return round(v, 2) if isinstance(v, float) else v


def by(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[r[key]].append(r)
    return d


def doc(doc_id, doc_type, title, text, **meta):
    return {"_id": doc_id, "doc_type": doc_type, "title": title, "text": text.strip(), "metadata": meta}


# ----------------------------------------------------------------- chunk builders
def build_chunks(S, notes):
    out = []
    g = lambda k: S.get(k, [])

    # --- overview
    if notes:
        lines = []
        for r in notes:
            vals = [str(v) for v in r.values() if v]
            lines.append(": ".join(vals))
        out.append(doc("overview", "overview", "Restaurant overview", "Urban Tandoor & Grill overview\n" + "\n".join(lines)))

    # --- lookups
    variants, aliases = by(g("Variants"), "Menu_ID"), by(g("Item_Aliases"), "Menu_ID")
    item_addons, branch_menu = by(g("Item_Addons"), "Menu_ID"), by(g("Branch_Menu"), "Menu_ID")
    addons = {a["Addon_ID"]: a for a in g("Addons")}
    recipes, avail = by(g("Recipes"), "Menu_ID"), {r["Menu_ID"]: r for r in g("Menu_Availability")}
    ing_unit = {i["Ingredient_ID"]: i["Unit"] for i in g("Ingredients")}
    branch_names = {b["Branch_ID"]: b["Branch_Name"] for b in g("Branches")}

    # --- menu items (sabse important: ek item = ek chunk, saari related info joined)
    for m in g("Menu_Items"):
        mid = m["Menu_ID"]
        t = [f"Menu item: {m['Item_Name']} ({mid})",
             f"Category: {m['Category']}. Type: {m['Item_Type']}. Status: {m['Catalog_Status']}.",
             f"Description: {m['Description']}.",
             f"Base price: {n(m['Base_Price_PKR'])} {m['Currency']}. Prep time: {m['Prep_Time_Min']} min. "
             f"Dietary: {m['Dietary_Hint']}. Allergens: {m['Allergen_Hint']} ({m['Allergen_Verified']}). "
             f"Service window: {m['Service_Window']}."]
        if variants.get(mid):
            t.append("Variants/sizes: " + "; ".join(f"{v['Variant_Name']} {n(v['Price_PKR'])} PKR" for v in variants[mid]))
        sel = [addons[a["Addon_ID"]] for a in item_addons.get(mid, []) if a["Selectable"] == "Yes" and a["Addon_ID"] in addons]
        if sel:
            t.append("Add-ons: " + "; ".join(f"{a['Addon_Name']} {n(a['Price_PKR'])} PKR" for a in sel))
        if aliases.get(mid):
            t.append("Customers may also call it: " + ", ".join(a["Customer_Phrase"] for a in aliases[mid]))
        for b in branch_menu.get(mid, []):
            t.append(f"At {b['Branch_Name']}: enabled for order={b['Enabled_For_Order']}, price {n(b['Price_PKR'])} PKR"
                     + (f", approx max portions in stock {n(b['Snapshot_Max_Portions'])}" if b.get("Snapshot_Max_Portions") is not None else "") + ".")
        if mid in avail:
            a = avail[mid]
            t.append(f"Stock availability: PECHS {a['PECHS_Status']} (max {a['PECHS_Max']}), "
                     f"Gulshan-e-Iqbal {a['Gulshan_Status']} (max {a['Gulshan_Max']}).")
        if recipes.get(mid):
            t.append("Ingredients per portion: " + ", ".join(
                f"{r['Ingredient_Name']} {n(r['Qty_Per_Portion'])} {ing_unit.get(r['Ingredient_ID'], '')}".strip() for r in recipes[mid]))
        hint = m["Dietary_Hint"] or ""
        diet = "non_veg" if hint.startswith("Non") else "ovo_veg" if hint.startswith("Ovo") else "veg_candidate"
        allergens = [] if (m["Allergen_Hint"] or "Not verified") == "Not verified" else [a.strip().lower() for a in m["Allergen_Hint"].split(",")]
        out.append(doc(f"menu_item:{mid}", "menu_item", m["Item_Name"], "\n".join(t),
                       menu_id=mid, category=m["Category"], price_pkr=m["Base_Price_PKR"],
                       item_type=m["Item_Type"], status=m["Catalog_Status"], dietary=diet, allergens=allergens,
                       allergen_verified=m["Allergen_Verified"], prep_time_min=m["Prep_Time_Min"],
                       orderable_branches=[b["Branch_Name"] for b in branch_menu.get(mid, []) if b["Enabled_For_Order"] == "Yes"],
                       service_window=m["Service_Window"],
                       aliases=sorted({a["Customer_Phrase"].lower() for a in aliases.get(mid, [])}),
                       variants=[{"name": v["Variant_Name"], "price": v["Price_PKR"], "approved": v["Approved_For_Orders"] == "Yes"}
                                 for v in variants.get(mid, [])],
                       max_portions={b["Branch_Name"]: b["Snapshot_Max_Portions"] for b in branch_menu.get(mid, [])
                                     if b.get("Snapshot_Max_Portions") is not None}))

    # --- categories (ek chunk)
    if g("Categories"):
        out.append(doc("categories", "category", "Menu categories",
                       "Menu categories:\n" + "\n".join(f"- {c['Category_Name']}: {c['Customer_Description']}" for c in g("Categories"))))

    # --- deals
    deal_items = by(g("Deal_Items"), "Deal_ID")
    for d in g("Deals"):
        items = ", ".join(f"{i['Qty']}x {i['Item_Name']}" for i in deal_items.get(d["Deal_ID"], []))
        t = (f"Deal: {d['Deal_Name']} ({d['Deal_ID']}). Type: {d['Deal_Type']}. {d['Description']}.\n"
             f"Price: {n(d['Deal_Price_PKR'])} {d['Currency']}. Includes: {items}.\n"
             f"Branches: {d['Branches']}. Service window: {d['Service_Window']}. Status: {d['Approval_Status']}. "
             f"Min spend: {d['Min_Spend_PKR']}. Bank discount stacking: {d['Stack_Bank_Discount']}. Notes: {d['Policy_Notes']}.")
        out.append(doc(f"deal:{d['Deal_ID']}", "deal", d["Deal_Name"], t, deal_id=d["Deal_ID"]))

    # --- rules + allergens
    superseded = {r["Supersedes"] for r in g("Restaurant_Info") if r.get("Supersedes")}
    for r in g("Service_Rules"):
        if r["Rule_Name"] in superseded:  # Restaurant_Info m naya (demo) value hai
            continue
        out.append(doc(f"rule:{r['Rule_ID']}", "rule", r["Rule_Name"],
                       f"Restaurant rule - {r['Rule_Name']}: {r['Value']}. Applies to: {r['Applies_To']}. "
                       f"Status: {r['Verification_Status']}. {r['Comment']}."))
    for a in g("Allergen_Guide"):
        out.append(doc(f"allergen:{a['Allergen_Code']}", "allergen", a["Display_Name"],
                       f"Allergen: {a['Display_Name']} ({a['Allergen_Code']}). Status: {a['Status']}. Policy: {a['Use_Policy']}."))

    # --- branches
    for b in g("Branches"):
        out.append(doc(f"branch:{b['Branch_ID']}", "branch", b["Branch_Name"],
                       f"Branch: {b['Branch_Name']} ({b['Branch_ID']}). Address: {b['Address_Demo']}. "
                       f"Tables: {b['Tables']}, seats: {b['Seats']}. Hours: {b['Hours']}. Status: {b['Status']}."))

    # --- ingredients (stock dono branches + supplier)
    stock, sup = by(g("Branch_Stock"), "Ingredient_ID"), {s["Supplier_ID"]: s for s in g("Suppliers")}
    for i in g("Ingredients"):
        s = sup.get(i["Supplier_ID"], {})
        t = [f"Ingredient: {i['Ingredient_Name']} ({i['Ingredient_ID']}). Category: {i['Category']}. Unit: {i['Unit']}. "
             f"Unit cost: {n(i['Unit_Cost_PKR'])} PKR. Reorder level: {n(i['Default_Reorder'])}, target stock: {n(i['Default_Target'])}. "
             f"Supplier: {s.get('Supplier_Name', i['Supplier_ID'])} ({s.get('Supply_Category', '')})."]
        for st in stock.get(i["Ingredient_ID"], []):
            t.append(f"Stock at {branch_names.get(st['Branch_ID'], st['Branch_ID'])}: on hand {n(st['On_Hand'])} {st['Unit']}, "
                     f"available {n(st['Available'])}, reserved {n(st['Reserved'])}, wastage {n(st['Wastage'])}, "
                     f"status {st['Stock_Status']}, suggested buy {n(st['Suggested_Buy'])}, updated {st['Updated_At']}.")
        out.append(doc(f"ingredient:{i['Ingredient_ID']}", "ingredient", i["Ingredient_Name"], "\n".join(t),
                       ingredient_id=i["Ingredient_ID"], category=i["Category"]))

    # --- suppliers
    for s in g("Suppliers"):
        out.append(doc(f"supplier:{s['Supplier_ID']}", "supplier", s["Supplier_Name"],
                       f"Supplier: {s['Supplier_Name']} ({s['Supplier_ID']}). Supplies: {s['Supply_Category']}. Verification: {s['Verification']}."))

    # --- stock movements
    names = {i["Ingredient_ID"]: i["Ingredient_Name"] for i in g("Ingredients")}
    for m in g("Stock_Movements"):
        out.append(doc(f"movement:{m['Movement_ID']}", "stock_movement", m["Movement_ID"],
                       f"Stock movement {m['Movement_ID']} on {m['Movement_Date']}: {m['Movement_Type']} of {n(m['Qty_Signed'])} {m['Unit']} "
                       f"{names.get(m['Ingredient_ID'], m['Ingredient_ID'])} at {branch_names.get(m['Branch_ID'], m['Branch_ID'])}. "
                       f"Reference {m['Reference']}. Reason: {m['Reason']}."))
    # --- restaurant info (contact, delivery, payment, policies) + machine-readable order policy
    for r in g("Restaurant_Info"):
        if r["Category"] == "Policy Config":
            cfg = json.loads(r["Value"])
            text = (f"Order policy: delivery fee PKR {cfg['delivery_fee_pkr']}, free delivery from PKR {cfg['free_delivery_above_pkr']}, "
                    f"minimum delivery order PKR {cfg['min_delivery_order_pkr']}, estimated delivery {cfg['delivery_eta']}, "
                    f"takeaway ready in {cfg['takeaway_eta']}, party size up to {cfg['max_party_size']}.")
            out.append(doc("info:policy", "policy", r["Title"], text, **cfg))
            continue
        scope = "" if r["Branch"] == "All" else f" ({r['Branch']})"
        out.append(doc(f"info:{r['Info_ID']}", "info", f"{r['Title']}{scope}",
                       f"Restaurant info - {r['Category']} - {r['Title']}{scope}: {r['Value']}", category=r["Category"]))
    return out


# ----------------------------------------------------------------- embeddings
def embed(client, texts):
    from google.genai import types
    for attempt in range(6):
        try:
            res = client.models.embed_content(
                model=EMBED_MODEL, contents=texts,
                config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT", output_dimensionality=DIMS))
            v = np.array([e.values for e in res.embeddings], dtype=float)
            return (v / np.linalg.norm(v, axis=1, keepdims=True)).tolist()  # 768-dim ko normalize karna zaroori hai
        except Exception as e:
            wait = 15 * (attempt + 1)
            print(f"  embed error ({str(e)[:80]}) - {wait}s baad retry")
            time.sleep(wait)
    raise RuntimeError("Embedding repeatedly fail hui")


def ensure_vector_index(col):
    from pymongo.operations import SearchIndexModel
    if any(i["name"] == INDEX_NAME for i in col.list_search_indexes()):
        print(f"Vector index '{INDEX_NAME}' pehle se hai.")
        return
    col.create_search_index(SearchIndexModel(
        name=INDEX_NAME, type="vectorSearch",
        definition={"fields": [
            {"type": "vector", "path": "embedding", "numDimensions": DIMS, "similarity": "cosine"},
            {"type": "filter", "path": "doc_type"}]}))
    print(f"Vector index '{INDEX_NAME}' ban gaya (Atlas m READY hone m 1-2 min lagte hain).")


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()

    sheets, notes = load_sheets()
    chunks = build_chunks(sheets, notes)
    for c in chunks:
        c["content_hash"] = hashlib.sha256((c["title"] + c["text"]).encode()).hexdigest()
        c["meta_hash"] = hashlib.sha256(json.dumps(c["metadata"], sort_keys=True, default=str).encode()).hexdigest()

    counts = defaultdict(int)
    for c in chunks:
        counts[c["doc_type"]] += 1
    print(f"{len(chunks)} chunks:", dict(counts))

    if args.dry_run:
        for t in ("menu_item", "ingredient", "deal"):
            c = next(c for c in chunks if c["doc_type"] == t)
            print(f"\n--- sample [{t}] {c['_id']} ---\n{c['text']}")
        return

    from google import genai
    from pymongo import MongoClient, UpdateOne

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    col = MongoClient(os.environ["MONGO_URI"])[os.environ["MONGO_DB"]][COLLECTION]
    if args.reset:
        col.delete_many({})
        print("Collection reset.")

    existing = {d["_id"]: d for d in col.find({}, {"content_hash": 1, "meta_hash": 1})}
    todo = [c for c in chunks if existing.get(c["_id"], {}).get("content_hash") != c["content_hash"]]
    todo_ids = {c["_id"] for c in todo}
    # text same, sirf metadata badla -> re-embed ke baghair metadata update (cheap)
    meta_only = [c for c in chunks if c["_id"] not in todo_ids and existing[c["_id"]].get("meta_hash") != c["meta_hash"]]
    if meta_only:
        col.bulk_write([UpdateOne({"_id": c["_id"]}, {"$set": {"metadata": c["metadata"], "meta_hash": c["meta_hash"]}}) for c in meta_only])
        print(f"Metadata-only updates (no embedding): {len(meta_only)}")
    print(f"Naye/changed: {len(todo)} | unchanged (skip): {len(chunks) - len(todo) - len(meta_only)}")

    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        vecs = embed(client, [f"{c['title']}\n{c['text']}" for c in batch])
        now = datetime.now(timezone.utc)
        col.bulk_write([UpdateOne({"_id": c["_id"]}, {"$set": {**{k: v for k, v in c.items() if k != "_id"},
                                                               "embedding": v, "updated_at": now}}, upsert=True)
                        for c, v in zip(batch, vecs)])
        print(f"  stored {min(i + BATCH, len(todo))}/{len(todo)}")
        time.sleep(2)  # free-tier rate limit

    # source se hat chuke records (deleted rows) hatao
    stale = set(existing) - {c["_id"] for c in chunks}
    if stale:
        col.delete_many({"_id": {"$in": list(stale)}})
        print(f"Removed {len(stale)} stale docs.")

    ensure_vector_index(col)
    print(f"Done. Total docs in MongoDB: {col.count_documents({})}")


if __name__ == "__main__":
    main()