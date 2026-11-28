"""
Step 3: FastAPI RAG server
Run:  uvicorn app.main:app --reload
Docs: http://127.0.0.1:8000/docs
"""
import os
import time
from collections import defaultdict

import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from google import genai
from google.genai import types
from pydantic import BaseModel
from pymongo import MongoClient

load_dotenv()

EMBED_MODEL = "gemini-embedding-001"
CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
DIMS, TOP_K, INDEX_NAME = 768, 12, "vector_index"
MAX_HISTORY = 6  # last 6 messages yaad rakho

SYSTEM_PROMPT = """You are the ordering/information assistant for Urban Tandoor & Grill (PECHS and Gulshan-e-Iqbal, Karachi).
Answer ONLY from the CONTEXT given below. Never invent items, prices, stock or policies.
- If the answer is not in the context, say you don't have that information.
- Reply in the same language/style as the customer (English or Roman Urdu).
- Prices are in PKR. If a price differs by branch, mention both.
- Stock numbers are a demo snapshot, not live stock; allergen info is unverified - say so if asked.
- You can only give information. You CANNOT place orders, add to a cart, take payment or confirm anything.
  Mention this ONLY when the customer asks to order/add/pay; otherwise do not repeat it.
- When the customer asks for a list (e.g. all vegetarian items, all deals), go through every item in the context and list all matches; mention draft/not-orderable items separately.
- Be short and direct. Use a short list only when listing several items."""

app = FastAPI(title="Urban Tandoor Assistant")
gen = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=30000))  # 30s timeout
col = MongoClient(os.environ["MONGO_URI"])[os.environ["MONGO_DB"]]["documents"]
sessions: dict[str, list] = defaultdict(list)


class Ask(BaseModel):
    question: str
    session_id: str = "default"


def with_retry(fn, tries=2):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            print(f"[gemini error, try {i + 1}/{tries}] {str(e)[:300]}", flush=True)  # uvicorn terminal m dikhega
            if i == tries - 1 or ("429" not in str(e) and "503" not in str(e)):
                raise
            time.sleep(5)


def embed_query(text: str) -> list[float]:
    res = with_retry(lambda: gen.models.embed_content(
        model=EMBED_MODEL, contents=text,
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=DIMS)))
    v = np.array(res.embeddings[0].values, dtype=float)
    return (v / np.linalg.norm(v)).tolist()


def retrieve(query: str, k: int = TOP_K) -> list[dict]:
    pipeline = [
        {"$vectorSearch": {"index": INDEX_NAME, "path": "embedding", "queryVector": embed_query(query),
                           "numCandidates": 150, "limit": k}},
        {"$project": {"_id": 1, "title": 1, "doc_type": 1, "text": 1, "score": {"$meta": "vectorSearchScore"}}},
    ]
    return list(col.aggregate(pipeline))


def condense(hist: list, q: str) -> str:
    """Follow-up sawal ko standalone sawal bana do ("aur uski price?" -> "Chicken Boneless ki price?")."""
    if not hist:
        return q
    convo = "\n".join(f"{'Customer' if m['role'] == 'user' else 'Assistant'}: {m['text']}" for m in hist[-4:])
    prompt = ("Rewrite the customer's last message as ONE standalone search query that includes the item/branch it refers to. "
              "Keep the original language. Output only the query.\n\n"
              f"{convo}\nCustomer: {q}\n\nStandalone query:")
    try:
        r = with_retry(lambda: gen.models.generate_content(
            model=CHAT_MODEL, contents=prompt, config=types.GenerateContentConfig(temperature=0)), tries=1)
        return (r.text or "").strip() or q
    except Exception:
        return q


@app.get("/health")
def health():
    return {"status": "ok", "docs": col.count_documents({}), "chat_model": CHAT_MODEL}


@app.post("/ask")
def ask(body: Ask):
    q, hist = body.question.strip(), sessions[body.session_id]
    if not q:
        raise HTTPException(400, "Empty question")

    search_q = condense(hist, q)
    print(f"[search query] {search_q}", flush=True)

    try:
        docs = retrieve(search_q)
    except Exception as e:
        raise HTTPException(500, f"Retrieval failed: {e}")
    if not docs:
        raise HTTPException(503, "Vector search ne kuch return nahi kiya. Atlas m 'vector_index' READY hai? (Atlas Search tab check karo)")

    context = "\n\n---\n\n".join(d["text"] for d in docs)
    contents = [types.Content(role=m["role"], parts=[types.Part(text=m["text"])]) for m in hist]
    contents.append(types.Content(role="user", parts=[types.Part(text=f"CONTEXT:\n{context}\n\nCUSTOMER QUESTION: {q}")]))

    try:
        resp = with_retry(lambda: gen.models.generate_content(
            model=CHAT_MODEL, contents=contents,
            config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, temperature=0.2)))
    except Exception as e:
        raise HTTPException(502, f"LLM error: {e}")

    answer = (resp.text or "").strip() or "Maazrat, jawab generate nahi ho saka."
    hist += [{"role": "user", "text": q}, {"role": "model", "text": answer}]
    del hist[:-MAX_HISTORY]

    return {"answer": answer,
            "sources": [{"id": d["_id"], "title": d["title"], "score": round(d["score"], 3)} for d in docs]}


@app.post("/reset")
def reset(session_id: str = "default"):
    sessions.pop(session_id, None)
    return {"status": "cleared"}