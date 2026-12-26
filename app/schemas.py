"""Request bodies."""
from pydantic import BaseModel


class Ask(BaseModel):
    question: str
    user_id: str = "guest"
    session_id: str = "default"


class TicketUpdate(BaseModel):
    status: str
