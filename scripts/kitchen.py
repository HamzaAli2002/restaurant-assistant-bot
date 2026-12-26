"""
Kitchen screen (terminal). Server chalta ho:  python scripts/kitchen.py [pechs|gulshan]
Commands:  r = refresh | start N | ready N | done N | cancel N | q = quit      (N = list number)
.env m STAFF_KEY set ho to wahi key header m jati hai.
"""
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()
API = "http://127.0.0.1:8000"
HEADERS = {"X-Staff-Key": os.getenv("STAFF_KEY")} if os.getenv("STAFF_KEY") else {}
branch = sys.argv[1] if len(sys.argv) > 1 else None
ACTION = {"start": "preparing", "ready": "ready", "done": "completed", "cancel": "cancelled"}


def fetch():
    r = requests.get(f"{API}/kitchen/tickets", params={"branch": branch} if branch else {}, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return [t for t in r.json() if t["status"] in ("new", "preparing", "ready")]


def show(tickets):
    print(f"\n=== KITCHEN {branch or 'ALL BRANCHES'}: {len(tickets)} open ticket(s) ===")
    for n, t in enumerate(tickets, 1):
        items = ", ".join(f"{i['qty']} x {i['name']}" + (f" ({i['variant']})" if i["variant"] else "") for i in t["items"])
        c = t["customer"]
        who = " ".join(str(x) for x in (c.get("name"), c.get("phone"), f"{c['party_size']} ppl" if c.get("party_size") else None,
                                         c.get("time"), c.get("address")) if x)
        print(f"[{n}] {t['_id']} | {t['branch']} | {t['order_type']} | {t['status'].upper()}\n     {items}\n     {who}")


tickets = []
while True:
    try:
        tickets = fetch()
        show(tickets)
        cmd = input("\nkitchen> ").strip().lower().split()
    except requests.exceptions.RequestException as e:
        sys.exit(f"Server/auth error: {e}")
    except (EOFError, KeyboardInterrupt):
        break
    if not cmd or cmd[0] == "r":
        continue
    if cmd[0] == "q":
        break
    if cmd[0] in ACTION and len(cmd) == 2 and cmd[1].isdigit() and 1 <= int(cmd[1]) <= len(tickets):
        t = tickets[int(cmd[1]) - 1]
        r = requests.post(f"{API}/kitchen/tickets/{t['_id']}/status", json={"status": ACTION[cmd[0]]}, headers=HEADERS, timeout=30)
        print("OK" if r.status_code == 200 else f"[{r.status_code}] {r.json().get('detail')}")
    else:
        print("Commands: r | start N | ready N | done N | cancel N | q")