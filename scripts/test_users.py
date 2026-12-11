"""Multi-user + multi-session isolation demo (server chalta ho): python scripts/test_users.py"""
import requests

API = "http://127.0.0.1:8000"
steps = [("ali", "default", "Chicken Biryani ki price kya hai?"), ("sara", "default", "Zinger Burger ki price kya hai?"),
         ("ali", "default", "aur uska prep time?"), ("sara", "default", "aur uska prep time?"),
         ("ali", "second", "aur uska prep time?")]  # nayi session: ali ko context yaad nahi hona chahiye
for u, s, _ in steps:
    requests.post(f"{API}/reset", params={"user_id": u, "session_id": s})
for user, sid, q in steps:
    r = requests.post(f"{API}/ask", json={"question": q, "user_id": user, "session_id": sid}, timeout=120).json()
    print(f"[{user}/{sid}] {q}\n   intent={r.get('intent')} -> {r.get('answer', r)}\n")