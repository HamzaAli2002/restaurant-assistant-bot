"""Order conversation: planner (LLM proposes actions) + turn handlers for ordering, status and complaints."""
import json

from app import config
from app.persona import CANNED, lang_key
from app.services import llm

PLAN_PROMPT = """You control the order system of a restaurant chatbot. Turn the customer's LATEST message into tool calls.
Return ONLY JSON: {"actions": [{"tool": "...", "args": {...}}]}
Tools:
- add_item {name, qty (default 1), variant (size, only if the customer said it), notes (only if said)}
- remove_item {name, qty (omit = remove the whole line)}
- set_order_type {type: "delivery" | "dining" | "takeaway"}  (home delivery = delivery; dine in / eat there = dining; pick up / take away = takeaway)
- set_branch {branch: "PECHS" | "Gulshan-e-Iqbal"}
- set_details {name, phone, address, party_size, time}  (time = pickup time for takeaway, arrival time for dining)
- show_order {}  (customer asks to see the order or the total)
- confirm_order {}  ONLY if CURRENT ORDER says awaiting_confirmation is true AND the customer clearly says yes/confirm/place it
- cancel_order {order_id optional}
Rules: include only what the customer said in the latest message; never invent details; use the customer's own words for item names;
several items = several add_item calls; no order action in the message = {"actions": []}."""

ORDER_INSTR = ("ORDER SYSTEM RESULT. Write a SHORT reply: say what was done (only things with ok=true), explain any ok=false message "
               "plainly and offer a fix. Then ask for ONE next missing detail; if missing_details is empty and order_ready_for_confirmation "
               "is true, ask the customer to confirm. Do NOT list items, prices or totals; the system adds the order summary itself. "
               "If tool_results is empty, use the conversation to help and ask what they would like to order.")


def order_snapshot(o):
    if not o:
        return {"exists": False}
    return {"exists": True, "type": o["order_type"], "branch": o["branch"], "details": o["details"],
            "items": [f"{i['qty']} x {i['name']}" + (f" ({i['variant']})" if i["variant"] else "") for i in o["items"]],
            "missing": config.orders.missing_labels(o), "awaiting_confirmation": bool(o.get("confirm_ready"))}


def order_ctx(uid, sid) -> str:
    """Intent classifier ko active draft ka context (chhote jawab 'gulshan', 'yes' order_request pehchane jayein)."""
    d = config.orders.get_draft(uid, sid)
    return json.dumps(order_snapshot(d), ensure_ascii=False) if d else "none"


def plan_actions(hist, draft, q) -> list:
    convo = "\n".join(f"{'Customer' if m['role'] == 'user' else 'Assistant'}: {m['text']}" for m in hist[-4:])
    prompt = (f"{PLAN_PROMPT}\n\nCURRENT ORDER: {json.dumps(order_snapshot(draft), ensure_ascii=False)}\n\n"
              f"CONVERSATION:\n{convo or '(none)'}\n\nCustomer: {q}\n\nJSON:")
    try:
        acts = llm.json_call(prompt).get("actions", [])
        return [a for a in acts if isinstance(a, dict)]
    except Exception as e:
        print(f"[plan failed] {str(e)[:150]}", flush=True)
        return []


def order_turn(uid, sid, q, hist, state, u):
    """-> (jawab, active_draft_order_id ya None)"""
    orders, lang = config.orders, lang_key(u)
    actions = plan_actions(hist, orders.get_draft(uid, sid), q)
    order, results = orders.apply(uid, sid, actions)
    flags = orders.finalize(order, results)
    print(f"[{uid}:{sid}] order actions={[a.get('tool') for a in actions]} results={[(r['tool'], r['ok']) for r in results]}", flush=True)
    for r in results:  # confirmation hamesha code ke template se (LLM ka "confirmed" kehna kafi nahi)
        if r["tool"] == "confirm_order" and r["ok"]:
            return orders.confirmed_text(order, lang), None
    draft_open = bool(order and order["status"] == "draft")
    payload = {"tool_results": [{"tool": r["tool"], "ok": r["ok"], "message": r["message"]} for r in results],
               "missing_details": orders.missing_labels(order) if draft_open else [],
               "order_ready_for_confirmation": bool(draft_open and flags["complete"])}
    lead = llm.answer_llm(hist, state, q, ORDER_INSTR, json.dumps(payload, ensure_ascii=False))
    shown = any(r["ok"] and r["tool"] in ("add_item", "remove_item", "show_order") for r in results) or payload["order_ready_for_confirmation"]
    block = "\n\n" + orders.summary_text(order, lang) if draft_open and order["items"] and shown else ""
    return lead + block, (order["_id"] if draft_open else None)


def status_turn(uid, u):
    o = config.orders.latest_order(uid, u["entities"].get("order_id"))
    return config.orders.status_text(o, lang_key(u)) if o else CANNED["no_order"][lang_key(u)]


def complaint_turn(uid, sid, q, hist, state, u):
    e = u["entities"]
    res = config.orders.file_complaint(uid, sid, e.get("complaint_category"), q, u["standalone_query"], e.get("order_id"))
    return llm.answer_llm(hist, state, q, "COMPLAINT LOGGED. Apologise sincerely and briefly, give the complaint id, mention the linked order id if any, "
                          "and say a manager will contact them within 24 hours. Do NOT promise refunds, discounts or compensation and do not blame anyone",
                          json.dumps(res))
