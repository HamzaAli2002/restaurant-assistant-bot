"""Har stage alag test + timing: python scripts/diagnose.py"""
import os, time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pymongo import MongoClient

load_dotenv()
gen = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=30000))
col = MongoClient(os.environ["MONGO_URI"])[os.environ["MONGO_DB"]]["documents"]

def step(name, fn):
    t = time.time()
    try:
        r = fn(); print(f"[OK  {time.time()-t:5.1f}s] {name}"); return r
    except Exception as e:
        print(f"[FAIL {time.time()-t:5.1f}s] {name}\n    {str(e)[:400]}"); return None

step("mongo docs count", lambda: print("   docs:", col.count_documents({})))
step("search indexes", lambda: print("   ", [(i["name"], i.get("status"), i.get("queryable")) for i in col.list_search_indexes()]))
emb = step("embed query", lambda: gen.models.embed_content(model="gemini-embedding-001", contents="chicken biryani price",
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=768)).embeddings[0].values)
if emb:
    step("vector search", lambda: print("   ", [d["title"] for d in col.aggregate([{"$vectorSearch": {"index": "vector_index",
        "path": "embedding", "queryVector": emb, "numCandidates": 100, "limit": 3}}])]))
for m in dict.fromkeys([os.getenv("GEMINI_CHAT_MODEL", "gemini-3.8-flash"), "gemini-2.5-flash-lite"]):
    step(f"generate with {m}", lambda: print("   ", gen.models.generate_content(model=m, contents="Say hi in 3 words").text))