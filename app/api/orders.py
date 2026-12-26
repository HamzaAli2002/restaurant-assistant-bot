"""Customer-facing order endpoints."""
from fastapi import APIRouter

from app import config

router = APIRouter()


@router.get("/orders")
def list_orders(user_id: str, session_id: str | None = None):
    uid, orders = user_id.strip().lower(), config.orders
    return [{"order_id": o["_id"], "session_id": o["session_id"], "status": o["status"], "type": o["order_type"],
             "branch": o["branch"], "items": o["items"], "details": o["details"],
             "totals": o.get("totals") or orders.totals(o)} for o in orders.list_orders(uid, session_id and session_id.strip().lower())]
