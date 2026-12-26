# Restaurant Assistant Bot: Project Report (Phases 01 to 03)

**Name:** Muhammad Hamza Ali  |  **Course:** Agentic AI, SMIT  |  **Repo:** https://github.com/HamzaAli2002/restaurant-assistant-bot

## 1. Goal

Take a restaurant's Excel data (Urban Tandoor & Grill, two branches in Karachi), turn it into searchable embeddings in MongoDB, and build an assistant on top that can answer questions, recommend food, take orders, track them, and handle complaints. The data pipeline had to be re-runnable so future data updates stay cheap and safe.

| Phase | Focus |
|---|---|
| 01 | Data pipeline (Excel → JSON → embeddings → MongoDB) and a basic RAG chat |
| 02 | Agent behaviour: persona, intent understanding, memory, recommendations, guardrails |
| 03 | Ordering: delivery / dining / takeaway, kitchen, order status, complaints, restaurant info |

## 2. Architecture

```
Excel -> JSON -> text chunks -> Gemini embeddings -> MongoDB Atlas (Vector Search)

message -> guardrails -> understand (intent, entities, rewrite)
        -> RAG | recommendation tool | order system | order status | complaint | fixed replies
        -> persona reply -> save history + state
```

| Layer | Choice | Why |
|---|---|---|
| Database | MongoDB Atlas (M0) | JSON-shaped documents, built-in vector search, free tier |
| Embeddings | `gemini-embedding-001`, 768 dims | Free tier, handles Roman Urdu queries, small vectors |
| LLM | Gemini flash-lite (set in `.env`) | Free tier, fast, easy to swap when models are retired |
| API | FastAPI | Simple, typed, automatic docs |

## 3. Phase 01: Data pipeline

- **Excel to JSON.** Improved the starter script: input/output folders, removal of empty rows and `Unnamed` columns, skipping the dashboard sheet, NaN to `null`.
- **Chunking.** Instead of embedding raw rows, related sheets are joined into readable chunks. A menu item chunk contains its details, sizes, add-ons, customer aliases, branch price and stock, and recipe. This keeps everything needed to answer one question in one place.
- **Embeddings and storage.** 768-dimension normalised vectors with cosine similarity, stored with a vector index. Documents use the `RETRIEVAL_DOCUMENT` task type and queries use `RETRIEVAL_QUERY`.
- **Incremental updates.** Each chunk has a content hash. A re-run embeds only changed chunks and deletes chunks whose source rows disappeared. Later, a second metadata hash let metadata-only changes update without re-embedding.

Result: 218 chunks at the end of Phase 01, 234 after Phase 03 (restaurant info added).

## 4. Phase 02: Agent behaviour

- **Persona.** "Zoya", a warm Karachi host: short answers, mirrors the customer's language, one emoji at most.
- **Intent understanding.** One LLM call returns the intent, language, a standalone rewrite of the question, and entities (item, branch, budget, party size, dietary need, allergens). The rewrite fixes follow-ups like "aur uska prep time?".
- **Memory.** Chat history per `user_id` and `session_id` in MongoDB, plus a small saved state (last item, branch, budget, dietary preference). Several users can chat at once without mixing contexts.
- **Recommendation tool.** `recommend_items` ranks with vector search, then filters on metadata: orderable now, branch, veg or non-veg, budget per person, allergens to avoid.
- **Guardrails in code.** Input validation and rate limiting, a prompt-injection filter, fixed replies for off-topic and attack messages, and an allergen safety note added by code. A separate document (`docs/SYSTEM_PROMPT.md`) analyses each prompt rule: why it exists, when it applies, how it is enforced, and where it is weak.

## 5. Phase 03: Ordering

**Design idea:** the LLM proposes actions, the code does the work. The planner returns JSON actions (`add_item`, `set_details`, `confirm_order`, and so on). `OrderSystem` validates and applies them, and builds every summary, total and confirmation message itself.

| Flow | Required details | Payment |
|---|---|---|
| Delivery | branch, name, phone, address (must be in a delivery area) | cash on delivery |
| Dining | branch, name, people (max 12), arrival time | pay at counter |
| Takeaway | branch, name, phone, pickup time | pay at counter |

- **Session ↔ order.** Every order stores its `session_id` and `user_id`; one active draft per session.
- **Kitchen.** Confirming an order creates a kitchen ticket. Staff move it through `new → preparing → ready → completed` using API endpoints or the terminal kitchen screen, and the customer-facing order status follows.
- **Order status.** Customers see only their own orders.
- **Complaints.** Logged with a reference number and linked to the latest order. The bot apologises and promises a manager reply within 24 hours, but never promises refunds.
- **Restaurant info.** Contact details, delivery areas, fees and policies were added as a new data sheet. These are demo values and are labelled as such.

**Rules enforced in code:** confirmation only after the customer has seen the final summary (and with no change since); draft items, unapproved sizes, wrong-branch items, breakfast items outside 06:00–12:00 and quantities above the stock snapshot are rejected; phone numbers and delivery areas are validated; delivery fee and minimum order are applied; an order can be cancelled until the kitchen starts preparing it.

## 6. Testing

| Test | What it covers | How |
|---|---|---|
| `test_agent_mock.py` | filters, continuity, user and session isolation, recommendations, routing, guardrails | fake LLM + in-memory DB |
| `test_orders_mock.py` | takeaway, delivery and dining flows, confirm guard, validation, fees, variants, ambiguity, stock limits, session↔order mapping, privacy, kitchen workflow, cancel rules, complaints | fake LLM + in-memory DB (10 checks, all passing) |
| `test_users.py` | three users chatting at the same time, plus a second session for one user | live, against the running server |

Live checks from Phase 01 on the real stack: price lookup, branch availability, ingredients with a spelling mistake, stock figures, deals, and an incremental update (one price changed: 1 chunk re-embedded, 217 skipped).

> **Add before submitting:** 3 or 4 screenshots or transcripts from your own live runs of Phase 02 and 03 (a recommendation, a full order, the kitchen screen, an order-status check, a complaint). The offline tests prove the logic; live runs prove the integration.

## 7. Problems and how they were solved

| Problem | Solution |
|---|---|
| Gemini free-tier rate limits (429) during embedding | Batches, short sleeps, retry with back-off |
| Chat timeouts hiding the real error | Request timeouts, fewer retries, error logging, a `diagnose.py` health script |
| Chat model unavailable or retired (503, 404) | Model name moved to `.env`; switched to a current flash-lite model |
| Bot claimed to "finalize" an order it could not place | First a prompt rule, then real ordering with code-built confirmations |
| Follow-ups ("aur uski price?") answered about the wrong item | LLM rewrite of the question, plus a second search using the previous question |
| List questions (vegetarian items, deals) came back incomplete | More retrieved chunks (8 → 12) and a "list every match" instruction |
| Changing a price still showed the old one | The price lives in three sheets; all must change together |
| Short answers mid-order ("gulshan", "yes") misclassified | The active order is passed to the intent classifier |
| Chicken Karahi Full could not be ordered | Data marks it not approved; the bot offers only Half |
| Contradicting rules ("minimum delivery: not configured") | New info sheet supersedes those rows during chunking |

## 8. Limitations

- Only 32 of 118 menu items are orderable (the rest are drafts in the source data).
- Stock is checked, not reduced. No online payment. `user_id` is a plain name, not a login.
- Restaurant contact, delivery areas and fees are demo values.
- LLM-based intent and planning can be wrong occasionally; code validation prevents bad orders, but the bot may need to ask again. Order turns use three LLM calls, so they are slower.
- Retrieval is top-k, so very broad questions may miss items.

## 9. Future work

- Authentication (so customer identity is real) and a staff login for the kitchen.
- Real stock deduction, online payment, and a web or WhatsApp front end.
- A price-consistency check across the three price sheets during embedding.
- Hybrid search (keyword + vector) and automated retrieval-quality tests.
- Urdu script support and multi-item voice ordering.

## 10. Conclusion

The project now covers the full path from spreadsheets to a working ordering assistant. The key design choices were to keep the data pipeline re-runnable, to let the LLM understand and propose while code validates and decides, and to keep safety rules in code rather than in the prompt.