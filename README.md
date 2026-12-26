# Restaurant Assistant Bot

A conversational assistant for **Urban Tandoor & Grill**, a two-branch restaurant in Karachi (PECHS and Gulshan-e-Iqbal). It answers menu questions from the restaurant's own data, recommends dishes, takes delivery / dining / takeaway orders, sends confirmed orders to a kitchen screen, reports order status, and logs complaints. It understands English and Roman Urdu.

The project was built in three phases:

| Phase | What it adds |
|---|---|
| **01: Data pipeline** | Excel → JSON → text chunks → Gemini embeddings → MongoDB Atlas (Vector Search), plus a basic RAG chat |
| **02: Agent behaviour** | Persona, intent understanding, conversation state, per-user sessions, recommendation tool, guardrails |
| **03: Ordering** | Order backend, delivery / dining / takeaway flows, kitchen tickets, order status, complaints, restaurant info |

## How a message is handled

```
message
  -> validation, rate limit, prompt-injection filter
  -> understand (intent + entities + standalone rewrite, aware of the active order)
       smalltalk / off-topic / attack ... short LLM reply or fixed reply
       recommendation .................... recommend_items tool (vector search + metadata filters)
       order_request ..................... LLM proposes actions -> OrderSystem validates and applies them
       order_status ...................... look up the customer's own order
       complaint ......................... log it, apologise, give a reference number
       everything else (menu, price, deals, info, payment) ... RAG over MongoDB embeddings
  -> persona reply (Zoya) + code-generated summaries -> save history and state
```

The LLM never decides prices, totals, order ids or confirmations. It only proposes actions; the code validates them and writes the numbers.

## Tech stack

Python 3.11, pandas / openpyxl, MongoDB Atlas (Vector Search), Google Gemini (`gemini-embedding-001` with 768 dimensions, plus a configurable chat model), FastAPI and Uvicorn.

## Project structure

```
restaurant-bot/
├── app/
│   ├── main.py                 # FastAPI app: guardrails, intent routing, RAG, recommendations, endpoints
│   └── orders.py               # Order backend: tools, flows, kitchen tickets, status, complaints
├── scripts/
│   ├── excel_to_json.py        # Excel -> JSON
│   ├── embed_to_mongo.py       # JSON -> chunks -> embeddings -> MongoDB (+ vector index)
│   ├── chat.py                 # Terminal chat client
│   ├── kitchen.py              # Terminal kitchen screen
│   ├── test_agent_mock.py      # Offline test: agent logic (no API / DB needed)
│   ├── test_orders_mock.py     # Offline test: ordering, kitchen, complaints
│   ├── test_users.py           # Live test: 3 users chatting at the same time
│   ├── test_mongo.py, diagnose.py, show_doc.py   # helpers
├── data/
│   ├── excel/                  # Source Excel files
│   └── json/                   # Converted JSON (menu, inventory, restaurant info)
├── docs/SYSTEM_PROMPT.md       # System prompt analysis (how / when / why)
├── .env.example
├── requirements.txt
└── README.md, REPORT.md
```

## Setup

```bash
git clone https://github.com/HamzaAli2002/restaurant-assistant-bot.git
cd restaurant-assistant-bot
python -m venv venv
venv\Scripts\activate           # macOS / Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS / Linux: cp .env.example .env
```

Fill in `.env`:

| Variable | Description |
|---|---|
| `MONGO_URI` | MongoDB Atlas connection string |
| `MONGO_DB` | Database name (default `urban_tandoor`) |
| `GEMINI_API_KEY` | Key from https://aistudio.google.com/apikey |
| `GEMINI_CHAT_MODEL` | Gemini chat model, for example `gemini-3.5-flash-lite` |
| `STAFF_KEY` | Optional. If set, kitchen endpoints require the `X-Staff-Key` header |

**MongoDB Atlas:** create a free M0 cluster, add a database user, allow your IP under Network Access, and paste the connection string into `MONGO_URI`. Check it with `python scripts/test_mongo.py`.

## Usage

```bash
# 1. Excel -> JSON (only if you start from Excel files in data/excel/)
python scripts/excel_to_json.py

# 2. Build chunks, embed, and store in MongoDB (safe to re-run)
python scripts/embed_to_mongo.py --dry-run   # preview only
python scripts/embed_to_mongo.py             # embeds only new or changed chunks
python scripts/embed_to_mongo.py --reset     # rebuild everything

# 3. Start the API (terminal 1)
uvicorn app.main:app --reload

# 4. Chat (terminal 2)
python scripts/chat.py

# 5. Kitchen screen (terminal 3)
python scripts/kitchen.py pechs
```

Chat commands: `/order` (show this session's orders), `/new` (new session), `/clear` (reset this session), `/debug` (intent, tool, state), `/sources`, `exit`. Kitchen commands: `r`, `start N`, `ready N`, `done N`, `cancel N`, `q`.

Example conversation:

```
You: 2 chikkan biryani
You: takeaway at pechs, name Ali, 0300 1234567, 8pm      (the bot shows the order summary)
You: yes                                                  (order id + ticket sent to the kitchen)
You: where is my order?
```

## Ordering

| | Delivery | Dining | Takeaway |
|---|---|---|---|
| Required details | branch, name, phone, address | branch, name, number of people (max 12), arrival time | branch, name, phone, pickup time |
| Payment | cash on delivery | pay at the counter | pay at the counter |
| Extra rules | address must fall in a delivery area; PKR 150 fee (free from PKR 2,500); minimum PKR 800 | | |

Safety rules enforced in code:

- An order is confirmed only when the customer says yes **after** seeing the final summary, with no change in between.
- Only Active items with an approved size can be ordered. Draft items, unapproved sizes, unavailable branches, breakfast items outside 06:00–12:00 and quantities above the stock snapshot are rejected.
- Customers can only see their own orders. An order can be cancelled until the kitchen starts preparing it.
- Confirmation text, order summaries and totals are built by code, not by the LLM.

Order lifecycle: `draft → in_kitchen → preparing → out_for_delivery / ready_for_pickup / ready_to_serve → completed` (or `cancelled`). Collections: `orders`, `kitchen_tickets`, `complaints`, `conversations`, `documents`.

## API

| Endpoint | Purpose |
|---|---|
| `POST /ask` | Chat (`question`, `user_id`, `session_id`) |
| `GET /orders?user_id=&session_id=` | A user's orders |
| `GET /kitchen/tickets?branch=&status=` | Kitchen tickets (staff) |
| `POST /kitchen/tickets/{id}/status` | Move a ticket forward (staff) |
| `GET /history`, `POST /reset`, `GET /health` | Conversation history, reset, health check |

Interactive docs: http://127.0.0.1:8000/docs

## Data pipeline

1. **Excel to JSON:** each sheet becomes a key; empty rows and columns are removed; missing values become `null`.
2. **Chunking:** related sheets are joined into readable chunks (a menu item chunk includes variants, add-ons, aliases, branch price and stock, and recipe). 234 chunks: 118 menu items, 60 ingredients, 17 restaurant-info, 8 allergens, 8 stock movements, 7 suppliers, 6 deals, 5 rules, 2 branches, plus category, overview and order-policy chunks.
3. **Embeddings:** `gemini-embedding-001`, 768 dimensions, normalised, cosine similarity.
4. **Storage:** MongoDB Atlas with a vector index and a filter on `doc_type`. Menu chunks also carry metadata (status, branches, variants, aliases, allergens, stock snapshot) that the recommendation and order tools use.
5. **Updates:** every chunk stores a content hash and a metadata hash. Re-running the script re-embeds only changed text, updates metadata-only changes without embedding, and removes rows that no longer exist.

## Testing

```bash
pip install httpx
python scripts/test_agent_mock.py     # agent logic, recommendation tool, guardrails
python scripts/test_orders_mock.py    # 3 order flows, validation, kitchen, status, cancel, complaints
python scripts/test_users.py          # live: 3 users at once (server must be running)
```

The two `*_mock` tests use a fake LLM and an in-memory database, so they need no API key or network.

## Known limitations

- Only 32 of the 118 menu items are orderable; the rest are drafts in the source data.
- Sizes marked "not approved" in the data (for example Chicken Karahi Full) cannot be ordered.
- Stock is checked against a snapshot but is not reduced when orders are placed.
- No online payment, and `user_id` is only a name (no login). Do not treat it as authentication.
- Restaurant contact details, delivery areas and fees are **demo values**, labelled as such in the data.
- Intent detection and action planning use the LLM, so they can occasionally be wrong. The code rejects invalid actions, but the bot may need to ask again.
- An order turn uses three LLM calls, so it is slower than a plain question.
- The Gemini free tier has rate limits and occasional capacity errors; the scripts retry automatically.

## Security

`.env` holds secrets and is excluded by `.gitignore`; only `.env.example` is committed. Rotate any key that is ever committed by mistake.