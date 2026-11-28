"""
Terminal chat client (FastAPI server pehle chalao).
Run:  python scripts/chat.py
Commands: /sources (sources on/off) | /clear (history saaf) | exit
"""
import sys
import uuid

import requests

API = "http://127.0.0.1:8000"
sid = str(uuid.uuid4())
show_sources = False

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    h = requests.get(f"{API}/health", timeout=10).json()
    print(f"Connected | {h['docs']} docs | model: {h['chat_model']}")
except Exception:
    sys.exit("Server nahi chal raha. Pehle: uvicorn app.main:app --reload")

print("Urban Tandoor Assistant - sawal poochho ('exit' likh kar band karo)\n")

while True:
    try:
        q = input("You: ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if not q:
        continue
    if q.lower() in {"exit", "quit", "q"}:
        break
    if q == "/sources":
        show_sources = not show_sources
        print(f"[sources {'ON' if show_sources else 'OFF'}]\n")
        continue
    if q == "/clear":
        requests.post(f"{API}/reset", params={"session_id": sid})
        print("[history cleared]\n")
        continue

    try:
        r = requests.post(f"{API}/ask", json={"question": q, "session_id": sid}, timeout=120)
        if r.status_code != 200:
            print(f"[error {r.status_code}] {r.json().get('detail', r.text)}\n")
            continue
        data = r.json()
        print(f"\nBot: {data['answer']}\n")
        if show_sources:
            for s in data["sources"]:
                print(f"   - {s['id']} ({s['title']}) score={s['score']}")
            print()
    except requests.exceptions.RequestException as e:
        print(f"[connection error] {e}\n")