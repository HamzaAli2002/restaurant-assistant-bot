"""Retrieval over MongoDB Atlas Vector Search."""
from app import config
from app.services import llm


def vsearch(query: str, k: int, doc_type: str | None = None, candidates: int = 150) -> list[dict]:
    vs = {"index": config.INDEX_NAME, "path": "embedding", "queryVector": llm.embed_query(query),
          "numCandidates": candidates, "limit": k}
    if doc_type:
        vs["filter"] = {"doc_type": doc_type}
    return list(config.col.aggregate([{"$vectorSearch": vs},
                                      {"$project": {"_id": 1, "title": 1, "doc_type": 1, "text": 1, "metadata": 1,
                                                    "score": {"$meta": "vectorSearchScore"}}}]))


def retrieve(standalone_query: str, q: str, hist: list) -> list[dict]:
    """Top-k chunks. Chhote follow-up pe pichle sawal ke saath bhi search (condense weak ho to bhi topic mil jaye)."""
    docs = vsearch(standalone_query, config.TOP_K)
    prev_q = next((m["text"] for m in reversed(hist) if m["role"] == "user"), "")
    if prev_q and len(q.split()) < 8:
        seen = {d["_id"] for d in docs}
        docs += [d for d in vsearch(f"{prev_q} {q}", 6) if d["_id"] not in seen]
    return docs
