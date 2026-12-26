"""
Terminal chat client (FastAPI server pehle chalao).
Run:  python scripts/chat.py
Commands: /order (is session ka order dikhao) | /new (nayi session) | /clear (is session ki history saaf) | /debug (intent/tool/state dikhao)
          /sources (retrieved chunks dikhao) | exit
"""
import sys
import uuid

import requests

API = "http://127.0.0.1:8000"
show_sources = show_debug = False

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

try:
    h = requests.get(f"{API}/health", timeout=10).json()
    print(f"Connected | {h['docs']} docs | model: {h['chat_model']} | bot: {h.get('bot', '')}")
except Exception:
    sys.exit("Server nahi chal raha. Pehle: uvicorn app.main:app --reload")

uid = "".join(c for c in input("Apna naam likho: ").strip().lower() if c.isalnum() or c in "_-")[:32] or "guest"
sid = "default"
print(f"Hi {uid}! Sawal poochho ('exit' = band, /new = nayi chat). Tumhari chat sirf tumhari hai.\n")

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
    if q == "/debug":
        show_debug = not show_debug
        print(f"[debug {'ON' if show_debug else 'OFF'}]\n")
        continue
    if q == "/order":
        try:
            for o in requests.get(f"{API}/orders", params={"user_id": uid, "session_id": sid}, timeout=30).json():
                items = ", ".join(f"{i['qty']} x {i['name']}" for i in o["items"]) or "(no items)"
                print(f"   {o['order_id']} | {o['status']} | {o['type']} | {o['branch']} | {items} | PKR {o['totals']['total']}")
            print()
        except Exception as e:
            print(f"[error] {e}\n")
        continue
    if q == "/new":
        sid = uuid.uuid4().hex[:8]
        print(f"[nayi session: {sid}]\n")
        continue
    if q == "/clear":
        requests.post(f"{API}/reset", params={"user_id": uid, "session_id": sid})
        print("[history cleared]\n")
        continue

    try:
        r = requests.post(f"{API}/ask", json={"question": q, "user_id": uid, "session_id": sid}, timeout=120)
        if r.status_code != 200:
            print(f"[error {r.status_code}] {r.json().get('detail', r.text)}\n")
            continue
        d = r.json()
        print(f"\nBot: {d['answer']}\n")
        if show_debug:
            print(f"   [intent={d.get('intent')} tool={d.get('tool')} session={sid}]\n   [state={d.get('state')}]\n")
        if show_sources and d.get("sources"):
            for s in d.get("sources", []):
                print(f"   - {s['id']} ({s['title']}) score={s['score']}")
            print()
    except requests.exceptions.RequestException as e:
        print(f"[connection error] {e}\n")