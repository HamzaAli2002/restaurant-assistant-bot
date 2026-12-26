"""Kitchen (staff) endpoints. .env m STAFF_KEY set ho to X-Staff-Key header zaroori hai."""
import os

from fastapi import APIRouter, Depends, Header, HTTPException

from app import config
from app.schemas import TicketUpdate

router = APIRouter(prefix="/kitchen")


def staff_auth(x_staff_key: str | None = Header(None)):
    key = os.getenv("STAFF_KEY")
    if key and x_staff_key != key:
        raise HTTPException(401, "Invalid staff key")


@router.get("/tickets", dependencies=[Depends(staff_auth)])
def kitchen_tickets(branch: str | None = None, status: str | None = None):
    return config.orders.list_tickets(branch, status)


@router.post("/tickets/{ticket_id}/status", dependencies=[Depends(staff_auth)])
def kitchen_update(ticket_id: str, body: TicketUpdate):
    t, problem = config.orders.advance_ticket(ticket_id, body.status)
    if problem:
        raise HTTPException(400, problem)
    return {"ticket": t["_id"], "status": t["status"]}
