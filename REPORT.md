# Restaurant Assistant BOT - Data Engineering Pipeline (Phase 01)

**Name:** Muhammad Hamza Ali  |  **Course:** Agentic AI, SMIT  |  **Repo:** https://github.com/HamzaAli2002/restaurant-assistant-bot

## 1. Objective
Restaurant (Urban Tandoor & Grill) ka Excel data ingest karna, structure aur document embeddings ke saath store karna, aur aisi pipeline banana jo future data injections/updates ke liye smooth ho. Is par ek chhota RAG assistant bana kar pipeline ko end-to-end verify kiya gaya.

## 2. Architecture
```
Excel -> JSON -> text chunks -> Gemini embeddings -> MongoDB Atlas (Vector Search)
Question -> embed -> $vectorSearch (top 12) -> Gemini LLM -> answer   (FastAPI + terminal client)
```
| Layer | Choice | Reason |
|---|---|---|
| Database | MongoDB Atlas (M0) | Instructor ne MongoDB bola; JSON documents natural fit; built-in Vector Search |
| Embeddings | `gemini-embedding-001`, 768 dims | Free tier, multilingual (Roman Urdu queries), chhota vector size |
| LLM | Gemini flash-lite (configurable via `.env`) | Free tier, fast |
| API | FastAPI | Assignment ke mutabiq |

## 3. Dataset
Do Excel workbooks: **Menu Catalog** (13 data sheets + dashboard) aur **Two-Branch Inventory** (branches, suppliers, ingredients, branch stock, recipes, menu availability, stock movements). Key facts: 118 menu items, 60 ingredients, 6 deals, 2 branches. Inventory/recipe data sirf pehle 32 menu items ko cover karta hai.

## 4. Implementation
**Step 1 - Excel -> JSON (`excel_to_json.py`).** Multi-sheet workbook ko `{sheet: [rows]}` JSON m badalta hai. Original script ko improve kiya: input/output folders, khali rows/columns aur `Unnamed` junk columns ki safai, `Dashboard` sheet skip, NaN -> null.

**Step 2 - Chunking + embeddings (`embed_to_mongo.py`).**
- Har row alag embed karne ki bajaye related sheets **join** karke ek readable chunk banaya (menu item = details + variants + add-ons + aliases + branch price/stock + recipe). Isse ek sawal ke liye zaroori info ek hi chunk m milti hai.
- 218 chunks (menu_item 118, ingredient 60, rule 7, allergen 8, deal 6, supplier 7, branch 2, stock_movement 8, category 1, overview 1).
- Embeddings normalized (768-dim), cosine similarity. Documents ke liye `RETRIEVAL_DOCUMENT`, queries ke liye `RETRIEVAL_QUERY`.
- MongoDB m `documents` collection + Atlas Vector Search index (`vector_index`, filter field `doc_type`).

**Step 3 - RAG API (`app/main.py`, `chat.py`).** `/ask` endpoint: query embed -> top-12 retrieval -> LLM jo sirf context se jawab deta hai. Session history aur follow-up query rewriting. Terminal client `chat.py`.

## 5. Future updates / idempotency
Har chunk ka SHA-256 hash save hota hai. Dobara run pe sirf changed chunks re-embed hote hain, deleted rows hat jati hain, index dobara nahi banta. **Test:** ek item ki price badli -> `Naye/changed: 1 | unchanged: 217`, chat m nayi price aayi.

## 6. Testing
| Sawal | Result |
|---|---|
| "Chicken biryani ki price kya hai?" | 420 PKR, dono branches (sahi) |
| "Gulshan branch m zinger burger available hai?" | Haan, 690 PKR (sahi) |
| "chikkan biryani m kya ingredients hain?" (spelling mistake) | Sahi ingredients mile (alias/semantic search) |
| "PECHS m chicken boneless ka stock?" | On hand/available/reserved/wastage sahi |
| "Kon se deals hain?" | 6 deals, draft status ke saath |
| "Masala fries add kar do" | Order se mana kiya, item draft hai bataya |

## 7. Problems aur fixes
| Problem | Fix |
|---|---|
| Gemini free-tier 429 rate limit embeddings ke dauran | Batches + sleep + retry with backoff |
| Chat timeout; retry loop asli error chhupa raha tha | Timeouts, kam retries, error logging, `diagnose.py` |
| Model unavailable (503 / purana model band) | Chat model `.env` se configurable; `gemini-3.5-flash-lite` use kiya |
| Bot ne order "add/finalize" karne ka jhoota daawa kiya | System prompt m clear rule: sirf information |
| Follow-up ("aur uski price?") ghalat item pe gaya | LLM se follow-up ko standalone query banwaya |
| List sawal (vegetarian, deals) adhoore | top-k 8 -> 12 aur list-completeness instruction |
| Price badalne pe purani price dikhi | Wajah: price 3 sheets m hai; teeno update karni hongi (data consistency issue) |

## 8. Limitations
- Top-k retrieval: bohot broad sawal m kuch items chhoot sakte hain.
- Price multiple sheets m hone se inconsistency ka risk.
- Stock demo snapshot hai; allergen info unverified; inventory sirf 32 items ke liye.
- Bot orders/payments nahi leta.
- Free-tier API limits.

## 9. Future work
- Embed script m price consistency check (Base vs Variant vs Branch).
- Hybrid search (keyword + vector) aur structured filters (category, branch, dietary).
- Live stock integration; order-taking tools (agentic phase).
- Automated retrieval tests.

## 10. Conclusion
Pipeline Excel se MongoDB embeddings tak automated aur re-runnable hai, aur RAG assistant se verify ho chuki hai. Design incremental updates ko support karta hai.
