"""
LIVE multi-user test: 3 users EK SAATH (threads) chat karte hain, har ka context alag hona chahiye.
Server chalta ho: uvicorn app.main:app --reload     Phir: python scripts/test_users.py
"""
import threading

import requests

API = "http://127.0.0.1:8000"
USERS = {  # user -> (sawal 1, keyword jo is user ke context m hona chahiye)
    "ali": ("Chicken Biryani ki price kya hai?", "biryani"),
    "sara": ("Zinger Burger ki price kya hai?", "zinger"),
    "bilal": ("Chicken Karahi ki price kya hai?", "karahi"),
}
FOLLOW_UP = "aur uska prep time?"  # item ka naam nahi: bot ko apne user ka context yaad hona chahiye
results = {}


def ask(user, q, sid="default"):
    r = requests.post(f"{API}/ask", json={"question": q, "user_id": user, "session_id": sid}, timeout=120)
    return r.json().get("answer", r.text)


def run(user):
    q1, _ = USERS[user]
    a1 = ask(user, q1)
    a2 = ask(user, FOLLOW_UP)
    results[user] = (q1, a1, a2)


for u in USERS:
    requests.post(f"{API}/reset", params={"user_id": u, "session_id": "default"})
    requests.post(f"{API}/reset", params={"user_id": u, "session_id": "second"})

threads = [threading.Thread(target=run, args=(u,)) for u in USERS]
[t.start() for t in threads]
[t.join() for t in threads]

ok = True
for u, (q1, a1, a2) in results.items():
    kw = USERS[u][1]
    state = requests.get(f"{API}/history", params={"user_id": u}).json().get("state", {})
    good = kw in str(state.get("last_item", "")).lower() or kw in a2.lower()
    ok &= good
    print(f"[{u}] {q1}\n   A1: {a1}\n   Follow-up: {FOLLOW_UP}\n   A2: {a2}\n   state: {state}\n   -> {'PASS' if good else 'FAIL'} (context '{kw}')\n")

# same user, nayi session: purana context nahi hona chahiye
a = ask("ali", FOLLOW_UP, "second")
print(f"[ali / session 'second'] {FOLLOW_UP}\n   A: {a}\n   (item pucha ya 'don't know' aaye to isolation theek hai; biryani ka prep time aaye to FAIL)\n")
print("ALL USERS ISOLATED OK" if ok else "ISOLATION PROBLEM")
