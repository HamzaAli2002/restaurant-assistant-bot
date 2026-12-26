"""Chat endpoints: /ask, /history, /reset, /health"""
from fastapi import APIRouter

from app import config
from app.persona import BOT_NAME
from app.schemas import Ask
from app.services import agent, guardrails, memory

router = APIRouter()


@router.get("/health")
def health():
    return {"status": "ok", "docs": config.col.count_documents({}), "chat_model": config.CHAT_MODEL, "bot": BOT_NAME}


@router.post("/ask")
def ask(body: Ask):
    uid, sid, q = guardrails.validate_request(body)
    return agent.respond(uid, sid, q)


@router.get("/history")
def history(user_id: str = "guest", session_id: str = "default"):
    msgs, state = memory.load_conv(user_id.strip().lower(), session_id.strip().lower())
    return {"messages": msgs, "state": state}


@router.post("/reset")
def reset(user_id: str = "guest", session_id: str = "default"):
    memory.delete_conv(user_id.strip().lower(), session_id.strip().lower())
    return {"status": "cleared"}
