"""Settings, constants and shared clients (Gemini, MongoDB, order system).
Doosre modules `from app import config` karke `config.gen`, `config.col`... use karte hain (tests ke liye patch karna aasan)."""
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pymongo import MongoClient

from app.orders import OrderSystem

load_dotenv()

EMBED_MODEL = "gemini-embedding-001"
CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
DIMS, TOP_K, INDEX_NAME = 768, 12, "vector_index"
MAX_HISTORY = 8                   # last 8 messages (4 turns) LLM ko jate hain
MAX_QUESTION_CHARS = 500
RATE_LIMIT, RATE_WINDOW = 20, 60  # 20 requests / minute / user

gen = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=30000))
_db = MongoClient(os.environ["MONGO_URI"])[os.environ["MONGO_DB"]]
col = _db["documents"]            # knowledge base (embeddings)
conv = _db["conversations"]       # per user + session: messages + state
orders = OrderSystem(_db, col)    # orders, kitchen_tickets, complaints
