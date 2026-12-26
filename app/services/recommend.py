"""Recommendation tool: vector ranking + metadata filters (orderable, branch, diet, budget, allergens)."""
from app.services import rag


def filter_candidates(cands: list[dict], f: dict, limit: int = 4) -> list[dict]:
    """Pure function: metadata ke hisaab se orderable + dietary + budget + allergen filter."""
    out = []
    budget, party = f.get("budget_pkr"), f.get("party_size") or 1
    per_person = (budget / party) if budget else None
    avoid = [a.lower() for a in (f.get("allergens_avoid") or [])]
    cat = (f.get("category") or "").lower()
    for c in cands:
        m = c.get("metadata") or {}
        if m.get("status") != "Active" or not m.get("orderable_branches"):
            continue
        if f.get("branch") and f["branch"] not in m["orderable_branches"]:
            continue
        if f.get("dietary") == "veg" and m.get("dietary") != "veg_candidate":
            continue
        if f.get("dietary") == "non_veg" and m.get("dietary") != "non_veg":
            continue
        if cat and cat not in (m.get("category") or "").lower():
            continue
        if "beverage" not in cat and m.get("item_type") == "Beverage":
            continue
        if per_person and m.get("price_pkr", 0) > per_person:
            continue
        if avoid and any(a in al or al in a for a in avoid for al in m.get("allergens", [])):
            continue
        out.append({"name": c["title"], "category": m.get("category"), "price_pkr": m.get("price_pkr"),
                    "prep_time_min": m.get("prep_time_min"), "dietary": m.get("dietary"),
                    "known_allergens": m.get("allergens") or "none listed (unverified)",
                    "available_at": m.get("orderable_branches")})
        if len(out) >= limit:
            break
    return out


def recommend_items(f: dict, limit: int = 4) -> dict:
    """TOOL: user ki preferences se orderable items suggest karta hai (vector rank + metadata filters)."""
    query = " ".join(str(x) for x in [f.get("taste"), f.get("category"), f.get("dietary"), "popular delicious dish"] if x)
    cands = rag.vsearch(query, 60, doc_type="menu_item")
    picks = filter_candidates(cands, f, limit)
    return {"filters_used": {k: v for k, v in f.items() if v not in (None, "", [])},
            "recommendations": picks,
            "note": "Only currently orderable (Active) items are included. Allergen data is unverified."}
