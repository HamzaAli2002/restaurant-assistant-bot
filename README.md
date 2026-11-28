# Restaurant Assistant Bot: Data Engineering Pipeline (Phase 01)

A data pipeline and retrieval-augmented (RAG) assistant for **Urban Tandoor & Grill**, a two-branch restaurant (PECHS and Gulshan-e-Iqbal, Karachi).

The pipeline converts the restaurant's Excel data to JSON, builds text chunks, generates embeddings with Google Gemini, and stores them in MongoDB Atlas with a vector search index. A FastAPI service then answers questions (in English or Roman Urdu) using only the stored data, and can be queried from the terminal.

```
Excel (.xlsx) -> JSON -> text chunks -> Gemini embeddings -> MongoDB Atlas (Vector Search)
                                                                      |
Terminal chat -> FastAPI /ask -> embed query -> $vectorSearch -> Gemini LLM -> answer
```

## Tech Stack

- Python 3.11
- pandas / openpyxl for Excel processing
- MongoDB Atlas with Atlas Vector Search
- Google Gemini: `gemini-embedding-001` (768 dimensions) for embeddings, plus a configurable chat model
- FastAPI and Uvicorn

## Project Structure

```
restaurant-bot/
├── app/
│   └── main.py                 # FastAPI RAG server (/ask, /health, /reset)
├── scripts/
│   ├── excel_to_json.py        # Step 1: Excel -> JSON
│   ├── embed_to_mongo.py       # Step 2: JSON -> chunks -> embeddings -> MongoDB
│   ├── chat.py                 # Step 3: terminal chat client
│   ├── test_mongo.py           # MongoDB connection test
│   ├── diagnose.py             # Per-stage health check with timings
│   └── show_doc.py             # Print the stored text of a chunk
├── data/
│   ├── excel/                  # Source Excel files
│   └── json/                   # Converted JSON files
├── .env.example
├── requirements.txt
└── README.md
```

## Setup

### 1. Clone and install

```bash
git clone https://github.com/HamzaAli2002/restaurant-assistant-bot
python -m venv venv

# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure environment variables

```bash
# Windows
copy .env.example .env
# macOS / Linux
cp .env.example .env
```

Then fill in `.env`:

| Variable | Description |
|---|---|
| `MONGO_URI` | MongoDB Atlas connection string |
| `MONGO_DB` | Database name (default: `urban_tandoor`) |
| `GEMINI_API_KEY` | API key from https://aistudio.google.com/apikey |
| `GEMINI_CHAT_MODEL` | Gemini chat model used for answers |

### 3. MongoDB Atlas

1. Create a free **M0** cluster at https://cloud.mongodb.com.
2. Under **Database Access**, create a user with read/write permissions.
3. Under **Network Access**, allow your IP address (or `0.0.0.0/0` for testing only).
4. Copy the connection string (**Connect → Drivers → Python**) into `MONGO_URI`.
5. Verify the connection: `python scripts/test_mongo.py`

## Usage

```bash
# 1. Convert Excel files (placed in data/excel/) to JSON (written to data/json/)
python scripts/excel_to_json.py

# 2. Build chunks, generate embeddings, and store them in MongoDB
python scripts/embed_to_mongo.py --dry-run   # preview chunks only; no API or database calls
python scripts/embed_to_mongo.py             # embed and upsert changed data
python scripts/embed_to_mongo.py --reset     # clear the collection and rebuild everything

# 3. Start the API server (terminal 1)
uvicorn app.main:app --reload

# 4. Start the chat client (terminal 2)
python scripts/chat.py
```

Chat commands: `/sources` toggles display of the retrieved chunks, `/clear` resets the conversation history, and `exit` quits. Interactive API docs are available at http://127.0.0.1:8000/docs.

Example questions:

- `What is the price of Chicken Biryani?`
- `Gulshan branch mein zinger burger available hai?`
- `Which deals do you have?`
- `PECHS mein chicken boneless ka stock kitna hai?`

## How the Pipeline Works

1. **Excel to JSON.** Each worksheet becomes a key containing a list of row objects. Empty rows, empty columns, and unnamed junk columns are removed; the `Dashboard` sheet is skipped; missing values become `null`.
2. **Chunking.** Related sheets are joined into readable text chunks instead of embedding raw rows. For example, one menu item chunk combines its details, variants, add-ons, customer aliases, per-branch price and stock, and recipe ingredients. This produces 218 chunks: 118 menu items, 60 ingredients, 6 deals, 7 rules, 8 allergens, 2 branches, 7 suppliers, 8 stock movements, 1 category summary, and 1 overview.
3. **Embeddings.** `gemini-embedding-001` with 768 dimensions, normalized, using cosine similarity. Documents are embedded with the `RETRIEVAL_DOCUMENT` task type and queries with `RETRIEVAL_QUERY`.
4. **Storage.** Documents live in the `documents` collection with these fields: `_id`, `doc_type`, `title`, `text`, `metadata`, `content_hash`, `embedding`, `updated_at`. An Atlas Vector Search index named `vector_index` is created automatically, with a filter on `doc_type`.
5. **Retrieval and answering.** Follow-up questions are rewritten into standalone queries, the top 12 chunks are retrieved, and the LLM answers using only that context.

## Handling Future Data Updates

Each chunk stores a SHA-256 `content_hash`. When `embed_to_mongo.py` runs again, it:

- re-embeds only chunks that are new or changed (unchanged chunks are skipped),
- removes documents whose source rows no longer exist,
- skips index creation if the vector index already exists.

For example, after changing one item's price in the JSON, the script reports `Changed: 1 | unchanged (skip): 217`.

> **Note:** A menu item's price appears in three sheets (`Menu_Items`, `Variants`, and `Branch_Menu`). Update all of them together, otherwise the chunk will contain conflicting prices.

## Known Limitations

- Retrieval is top-k based, so very broad questions (such as "list everything") may miss some items.
- Prices are stored in multiple sheets, so inconsistent edits can produce conflicting answers.
- The inventory data covers only the first 32 menu items, and stock figures are a demo snapshot, not live data.
- Allergen information in the dataset is marked as unverified.
- The assistant provides information only. It cannot place orders or take payments.
- The Gemini free tier has rate limits (HTTP 429) and occasional capacity errors (HTTP 503). The scripts retry automatically, but runs can be slow.

## Security

The `.env` file contains secrets and is excluded from version control through `.gitignore`. Only `.env.example` is committed. If a key or password is ever committed by mistake, rotate it immediately.