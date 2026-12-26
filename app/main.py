"""
Urban Tandoor Assistant - FastAPI entry point.
Run:  uvicorn app.main:app --reload      Docs: http://127.0.0.1:8000/docs
"""
from fastapi import FastAPI

from app.api import chat, kitchen, orders

app = FastAPI(title="Urban Tandoor Assistant")
for router in (chat.router, orders.router, kitchen.router):
    app.include_router(router)
