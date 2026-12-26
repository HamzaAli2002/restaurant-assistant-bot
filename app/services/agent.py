"""Agent orchestration: ek message ka poora safar.
guardrails -> understand -> route (RAG | recommendation | order | status | complaint | fixed replies) -> save"""
import json
import re

from fastapi import HTTPException

from app import config
from app.persona import CANNED, lang_key
from app.services import guardrails, llm, order_flow, rag, recommend, understanding
from app.services.memory import load_conv, save_conv


def _answer_with_rag(hist, state, q, u, meta):
    try:
        docs = rag.retrieve(u["standalone_query"], q, hist)
    except Exception as e:
        raise HTTPException(500, f"Retrieval failed: {e}")
    if not docs:
        raise HTTPException(503, "Vector search ne kuch return nahi kiya. Atlas m 'vector_index' READY hai?")
    meta["sources"] = [{"id": d["_id"], "title": d["title"], "score": round(d["score"], 3)} for d in docs]
    try:
        return llm.answer_llm(hist, state, q, "CONTEXT", "\n\n---\n\n".join(d["text"] for d in docs))
    except Exception as e:
        raise HTTPException(502, f"LLM error: {e}")


def _answer_with_recommendation(hist, state, q, meta):
    try:
        result = recommend.recommend_items(state)
    except Exception as e:
        raise HTTPException(500, f"Recommendation tool failed: {e}")
    meta["tool"] = "recommend_items"
    return llm.answer_llm(hist, state, q, "TOOL RESULT (recommend only from these; if the list is empty say nothing matched and suggest relaxing a filter)",
                          json.dumps(result, ensure_ascii=False, indent=1))


def respond(uid: str, sid: str, q: str) -> dict:
    hist, state = load_conv(uid, sid)
    meta = {"intent": None, "tool": None, "sources": []}

    # ---- guardrail 1: rule-based injection check (LLM se pehle)
    if guardrails.is_injection(q):
        u = {"language": "roman_urdu" if re.search(r"\b(kya|hai|karo|batao|mujhe)\b", q, re.I) else "english"}
        answer, meta["intent"] = CANNED["attack"][lang_key(u)], "prompt_attack"
        print(f"[{uid}:{sid}] BLOCKED injection: {q[:80]}", flush=True)
    else:
        u = understanding.understand(hist, state, q, order_flow.order_ctx(uid, sid))
        intent = meta["intent"] = u["intent"]
        state = understanding.merge_state(state, u["entities"])
        print(f"[{uid}:{sid}] intent={intent} query={u['standalone_query']!r}", flush=True)

        # ---- guardrail 2: intent-based routing
        if intent == "prompt_attack":
            answer = CANNED["attack"][lang_key(u)]
        elif intent == "order_request":
            answer, active = order_flow.order_turn(uid, sid, q, hist, state, u)
            meta["tool"] = "order"
            state = {**state, "order_id": active} if active else {k: v for k, v in state.items() if k != "order_id"}
        elif intent == "order_status":
            answer, meta["tool"] = order_flow.status_turn(uid, u), "order_status"
        elif intent == "complaint":
            answer, meta["tool"] = order_flow.complaint_turn(uid, sid, q, hist, state, u), "complaint"
        elif intent == "off_topic":
            answer = CANNED["off_topic"][lang_key(u)]
        elif intent == "smalltalk":
            answer = llm.answer_llm(hist, state, q, "NOTE", "No restaurant data needed. Greet/thank briefly and offer help with menu, deals or recommendations.")
        elif intent == "recommendation":
            answer = _answer_with_recommendation(hist, state, q, meta)
        else:  # RAG
            answer = _answer_with_rag(hist, state, q, u, meta)

        # ---- guardrail 3: allergen safety line (deterministic, LLM par depend nahi)
        if intent == "dietary_allergen" or u["entities"].get("allergens_avoid"):
            answer += "\n\n" + CANNED["allergen"][lang_key(u)]

    save_conv(uid, sid, [{"role": "user", "text": q}, {"role": "model", "text": answer}], state)
    return {"answer": answer, "intent": meta["intent"], "tool": meta["tool"], "state": state, "sources": meta["sources"]}
