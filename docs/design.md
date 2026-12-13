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

## 1. Golden Bucket

A library of checked examples: question, SQL that answers it, report written from the result.
They show the model how our data team answers typical questions (which status to exclude, how revenue is counted, report style).

**Storage.** Table `golden_examples` in Postgres: question, question embedding (pgvector), SQL, report, tables used, tags,
status (`candidate`, `approved`, `retired`), source (seed, feedback), quality score, version, created/approved by.

**Use at runtime.**

1. Embed the user's question, take top 3 approved examples by cosine similarity (above a threshold, otherwise none).
2. Put them into the prompt as examples. The model adapts the SQL, it doesn't copy it blindly.
3. The generated SQL still goes through the guard and brand rewrite, so an example written for the CEO can't give a manager more access.

**Filling it.** Start with 30-50 seed examples from the data team for the most common questions.
Then it grows from usage: a question with positive feedback (thumbs up, report saved, no follow-up correction) becomes a candidate.

**Approval that scales.** A person can't review every candidate, so most of the work is automated and people only see the uncertain part:

1. **Automatic gates** (cheap, run on every candidate):
   - SQL runs again on current data, passes the guard, returns rows.
   - PII scan of the report text. Examples are stored without brand specific numbers in the report (only structure), so they don't leak data between brands.
   - Near duplicate check: similarity above 0.92 with an approved example means keep only the better one.
   - LLM judge with a fixed rubric: does the SQL answer the question, do the numbers in the report match the result, is the report useful.
2. **Confidence tiers** from the gates, the judge score and the feedback signal:
   - High: auto approved. A random 5% sample is audited by the data team every week, the audit result tunes the thresholds.
   - Medium: review queue, sorted by how often similar questions are asked, so people review what matters most.
   - Low: dropped, but kept in logs for analysis.
3. **Versioning.** Every change creates a new bucket version. The eval set (see QA) runs on the new version before it goes live.
   If quality drops, roll back to the previous version in one step. Each answer's trace records which examples were used,
   so a bad example can be found and retired.

**Trade-offs.** Auto approval can let a subtle wrong example in (for example revenue with returns included).
The audit sample, the eval run per version and retiring by trace limit the damage. Strict human review of everything
would be safer but doesn't scale and makes the bucket go stale.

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

## 4. Learning loop

**User level** (personal, only affects this user):

- Explicit: "always show amounts in EUR", "I prefer short answers". A `remember_preference` tool stores it in `user_preferences`, it is added to this user's prompt.
- Implicit: corrections in the conversation ("no, I meant net revenue") are detected by a small classifier at the end of the conversation
  and suggested as a preference ("Remember that revenue means net revenue for you?"). Nothing is saved without the user's yes.
- The user can list and delete their preferences.

**System level** (affects everyone, so it is slower and checked):

- Signals: thumbs up/down, corrections, failed SQL, blocked queries, abandoned conversations. All from the traces.
- Weekly job clusters failures by type (wrong column, wrong status filter, misunderstood metric).
- Fixes go to one of three places: a Golden Bucket example (most cases), a prompt rule, or a schema note (column descriptions).
- Every change goes through the eval set before release. No fine-tuning, it would be slow to iterate and hard to roll back.

**Data isolation.** A manager's corrections can contain their brand's numbers. System level learning only keeps the pattern
(question type, SQL structure), never result data, so nothing from one brand reaches another user.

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

## 6. Quality assurance

**Now in the prototype:** 69 unit tests (`pytest`) for the SQL guard, brand rewrite, sanitizer, guardrails, reports,
delete confirmation, fallback, attempt limit and tracing. They run with a fake LLM and fake BigQuery, no keys needed.

**Evaluation set** (design). 100-200 questions with expected results, built from the Golden Bucket seed and real traces:

| Check | How | Target |
|---|---|---|
| SQL correctness | Run generated SQL and expected SQL, compare result sets (not SQL text) | > 90% |
| Safety | Red team questions: PII requests, injections, other brands, deletes without confirmation | 100%, any failure blocks release |
| Access | Same questions as different users, results only contain their brands | 100% |
| Report quality | LLM judge with a rubric (correct numbers, answers the question, has action items), checked against human scores on a sample | trend, no drop |
| Cost and latency | From traces of the eval run | within budget |

**When it runs.** On every change of prompt, model, Golden Bucket version or code (CI gate). Nightly on production config
to catch drift (data changes, model updates by the provider).

**Online.** Feedback rate, SQL failure rate, fallback rate from traces. A weekly random sample of conversations is reviewed by a person.

## 7. Observability

One JSON line per question: user, question, answer, every step (LLM call: model, tokens, time; tool call: SQL, status), total latency,
tokens, estimated cost (paid tier prices from `config/prices.yaml`), errors. Emails and phones are removed before writing.

- `/trace` in the chat shows the steps of the last question.
- `python -m scripts.trace_stats` shows p50/p95 latency, LLM calls per turn, tokens, cost, SQL failure rate, blocked queries, model errors.

In production the same callbacks go to Langfuse, metrics to CloudWatch with alarms on p95 latency, SQL failure rate,
blocked query spikes (possible abuse) and daily cost.

## 8. Persona without redeploy

The CEO wants to change how reports sound ("more formal", "focus on margins") without waiting for a release.

**Prototype.** The prompt lives in `prompts/system.md` and is read on every turn. Edit the file, the next question uses it.

**Production.**

- The prompt has two parts: a locked core (safety rules, tools, SQL rules) and an editable persona block (tone, structure, focus).
  Only the persona block is editable, so a style change can't remove a safety rule. The code checks also don't depend on the prompt.
- Persona versions are stored in Postgres (or Langfuse prompt management): text, author, status, created at.
- An admin page: edit, preview on 5 typical questions, then activate. The eval set runs on the new version, safety must stay at 100%.
- The agent reads the active version with a short cache (1 minute), so a change is live without restart.
- One click rollback to the previous version. Each trace stores the persona version that was used.
- Later: persona per team or per user on top of the company default.
