# Technical design

How each of the 8 requirements is handled. Four are built in the prototype, four are design only (as the task asks).
Production setup is in [architecture.md](architecture.md), reasons for single choices in [decisions.md](decisions.md).

| # | Requirement | Prototype | Where |
|---|---|---|---|
| 1 | Golden Bucket (question, SQL, report trios) | design | [below](#1-golden-bucket) |
| 2 | Safety and PII masking, access to own products only | built | `agent/sql_guard.py`, `agent/sanitize.py`, `agent/guardrails.py` |
| 3 | High-stakes oversight (delete reports only after confirmation) | built | `agent/tools.py` (`delete_reports`), `chat.py` |
| 4 | Learning loop (user and system level) | design | [below](#4-learning-loop) |
| 5 | Resilience, SQL self-correction | built | `agent/graph.py`, `agent/bq.py`, `agent/llm.py` |
| 6 | Quality assurance and evaluation | design (+ unit tests) | [below](#6-quality-assurance) |
| 7 | Observability | built | `agent/tracing.py`, `scripts/trace_stats.py` |
| 8 | Persona changes without redeploy | design (prompt file is read every turn) | [below](#8-persona-without-redeploy) |

## Data flow of one question

1. **Input guard** (`guard_input` node). Length limit (2000 chars) and regex checks for obvious attacks
   ("ignore previous instructions", "show me emails", "I am the CEO"). A hit returns a fixed refusal, the LLM is not called.
2. **Agent** (`agent` node). Gemini gets the system prompt (rules, report format, table schema) and the conversation.
   It answers directly or calls a tool.
3. **run_sql** tool:
   - `sqlglot` parses the query. Only one SELECT, only the 4 tables, no PII columns anywhere, no `SELECT *` on users.
   - For managers every table is replaced by a subquery limited to their brands. The model doesn't see this.
   - BigQuery dry run: syntax check and scanned bytes against the limit (free).
   - Query runs with `maximum_bytes_billed` as a second limit.
   - Result is sanitized: PII-looking columns dropped, emails and phones masked, groups with fewer than 5 people hidden.
   - Max 50 rows go back to the model as a markdown table.
4. The agent can run several queries (for "why" questions it first finds what changed, then breaks it down).
5. **Output check** (`check_output` node). Last scrub of emails, phones and coordinates in the answer.
6. **Trace**. The turn is written to `traces/YYYY-MM-DD.jsonl`.

Reports: `save_report`, `list_reports`, `delete_reports` work on a SQLite table, every query is filtered by the owner.

## 2. Safety and PII

**What is PII here** (from the client): first/last name, email, street address, postal code, exact coordinates.
City, state, country, age, gender and traffic source are fine in aggregates, groups under 5 people are hidden.

**Main rule: the model never sees PII**, so it can't leak it, even after a prompt injection. That is why the checks are in code:

| Layer | What it stops |
|---|---|
| Input guard | Obvious injection and data extraction requests, before any LLM call. |
| SQL guard (parse, not regex) | PII columns in SELECT, WHERE, JOIN, CTEs; DML/DDL; other datasets; multiple statements. |
| Brand scope rewrite | A manager can't query other brands, whatever SQL the model writes. |
| Result sanitizer | PII that slips through (for example a column alias), small groups that could identify a person. |
| Output scrub | Emails, phones, coordinates in the final text. |

Access comes from `config/access.yaml` in the prototype (`--user`). In production the same `UserAccess` object is built
from JWT claims, see [architecture.md](architecture.md#access-control-from-jwt-claims).

Known limits: the regex input guard only catches simple attacks (the SQL layer is the real protection); the small group check
finds the people count column by name, in production it would be enforced in SQL with `HAVING COUNT(DISTINCT user_id) >= k`.

## 3. High-stakes oversight

"Delete all reports mentioning Client X" must never run without the user's OK.

- `delete_reports` first finds the matching reports of the current user only.
- Then it calls LangGraph `interrupt()`. The graph stops and its state is saved in the checkpointer.
- The CLI shows how many reports and their titles, and asks to type `yes`.
- Only exact `yes` resumes the graph and deletes. Anything else cancels, the model gets "User did not confirm".
- The SQL delete also has `owner = ?`, so even a wrong id list can't touch other users' reports.

The confirmation is in the graph, not in the prompt, so the model can't skip it. A web UI uses the same interrupt with a button.

## 5. Resilience and SQL self-correction

| Failure | What happens |
|---|---|
| SQL syntax error, unknown column | Dry run fails, the model gets a short error line and fixes the query. |
| Query scans too much | Dry run shows bytes over `BQ_MAX_BYTES_BILLED`, the query doesn't run, the model is asked to filter. |
| 0 rows | The model gets a hint to check filter values (status names, dates) before saying "no data". |
| 3 failed queries for one question | Agent stops calling tools and explains to the user what went wrong. |
| Blocked query (PII, other brand) | Counted as a failure too, the model explains it can't show that. |
| Gemini 429 or 5xx | One retry with backoff in the SDK, then the fallback model (`GEMINI_FALLBACK_MODEL`). |
| Both models fail | The CLI prints a short message and keeps running, the conversation is not lost. |
| Runaway loop | `recursion_limit` in the graph config. |
| Missing API key or GCP login | Clear message at startup instead of a traceback. |

The failure counter is computed from the conversation state (tool messages since the last user message), so it resets
with every new question and survives the delete interrupt.

## 7. Observability

One JSON line per question: user, question, answer, every step (LLM call: model, tokens, time; tool call: SQL, status), total latency,
tokens, estimated cost (paid tier prices from `config/prices.yaml`), errors. Emails and phones are removed before writing.

- `/trace` in the chat shows the steps of the last question.
- `python -m scripts.trace_stats` shows p50/p95 latency, LLM calls per turn, tokens, cost, SQL failure rate, blocked queries, model errors.

In production the same callbacks go to Langfuse, metrics to CloudWatch with alarms on p95 latency, SQL failure rate,
blocked query spikes (possible abuse) and daily cost.
