# retail-data-agent

Chat agent for data analysis on the `bigquery-public-data.thelook_ecommerce` dataset.
Executives ask questions in plain English, the agent writes SQL, runs it on BigQuery and explains the result.

Python 3.11+, LangGraph, Gemini, BigQuery. CLI chat.

## How it works

```mermaid
flowchart TB
    U[User in CLI] --> G[guard_input<br/>injection and size check]
    G -- refused --> U
    G --> A[agent<br/>Gemini + tools]
    A -- answer --> O[check_output<br/>PII scrub]
    O --> U
    A -- tool call --> TOOLS
    TOOLS -- result --> A

    subgraph TOOLS[tools]
        S[run_sql] --> SG[SQL guard<br/>parse, block PII, brand scope]
        SG --> DR[BigQuery dry run]
        DR --> BQ[(BigQuery<br/>thelook_ecommerce)]
        BQ --> SAN[sanitize result<br/>drop PII, hide groups under 5]
        R[save / list / delete reports] --> DB[(SQLite)]
    end
```

- The model only writes SQL. Code checks it, rewrites it for the user's brands and runs it. PII never reaches the model.
- Deleting reports stops the graph (`interrupt`) and waits for the user to type `yes`.
- Failed queries go back to the model to fix, max 3 times per question. Rate limits switch to a fallback model.
- Every turn is traced to a JSONL file.

Technical design for all 8 requirements: [docs/design.md](docs/design.md)

Production architecture on AWS: [docs/architecture.md](docs/architecture.md)

Design decisions with reasons and trade-offs: [docs/decisions.md](docs/decisions.md)

## Why LangGraph

I have about 5 years in NLP and LLM work, the last part of it on agents in production at ImmoScout24 (and NLP models before that at AutoScout24). There I built support agents with LangGraph: ReAct loops with tool calling, multi-agent setups, self-reflection, confidence based routing and human-in-the-loop handoff. So this is the framework I know best, including where it gets in the way.

For this task it fits well: the SQL loop with self-correction is a graph with a retry limit, the delete confirmation is a built-in `interrupt`, conversation memory is a checkpointer, and guards are separate nodes that the model can't skip. Callbacks gave me tracing without touching the graph.

What I considered: plain function calling with the Gemini SDK (less code, but I'd write state, interrupts and retries myself), Google ADK (good Gemini integration, but I have less experience with it and the reviewer asked to explain my own level), CrewAI (too high level for strict control over SQL and access).

## Setup

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

In `.env` you need `GOOGLE_API_KEY` (Google AI Studio key) and `GCP_PROJECT_ID` (any GCP project with BigQuery API enabled,
queries on the public dataset are billed to it, the free tier of 1 TB per month is more than enough).

Authenticate to GCP:

```
gcloud auth application-default login
```

On Windows (PowerShell): activate with `.venv\Scripts\activate`, or skip it and call `.venv\Scripts\python` directly.
If PowerShell blocks `gcloud` scripts, use `gcloud.cmd auth application-default login`.

Check that BigQuery works:

```
python -m scripts.check_bq
```

Notes about the tables, joins and PII columns: [docs/dataset_notes.md](docs/dataset_notes.md)

## Run

```
python chat.py --user ceo
```

Users and their brands are in `config/access.yaml` (`ceo` sees everything, `alice`, `bob`, `carol` only their brands).
Inside the chat: `/reset` starts a new conversation, `/reports` lists your saved reports, `/trace` shows what the agent did for the last question, `/help` shows commands, `exit` quits.

Reports are saved in a local SQLite file (`REPORTS_DB`, default `reports.db`). Each user only sees their own reports.

Deleting reports ("delete all reports about Client X", "delete the reports we made in this conversation") always shows the list first and only deletes after you type `yes`.

The free Gemini tier has a small daily limit per model. When the main model (`GEMINI_MODEL`) returns a rate limit or a server error,
the agent switches to `GEMINI_FALLBACK_MODEL` for that call. If both are out of quota the chat prints a short message and keeps running.

Every query is checked with a BigQuery dry run first (free), so broken SQL and too big scans never run.
If a query fails, the agent fixes it itself, up to 3 attempts per question.

## Example run

From a run on my Windows laptop on 11 Dec (answers shortened, numbers are real).
The report and delete part ran on `gemini-3.5-flash-lite` after the main model hit the free tier limit.

```
> python chat.py --user ceo
Hi CEO! Ask me about sales, customers or products. Type /help for commands.

> What data is available?
Four areas: customers (~100k profiles, demographics, traffic source), product catalog (~29k products,
Men/Women departments, price, cost), orders (~125k, statuses Complete/Shipped/Processing/Cancelled/Returned)
and order items (~181k). Data from Jan 2019 until now. I can help with revenue trends, product and brand
performance, customer demographics and channel efficiency.

> Show monthly revenue for 2024
2024 net revenue was $1,166,461, +40% vs 2023 ($833,546). Every month grew 24-59% year over year,
from May revenue stayed above $100k, peak in December ($113,554).

| Month | 2024 | 2023 | YoY | Orders | Customers |
|---|---|---|---|---|---|
| Jan | 90,123 | 58,471 | +54% | 961 | 957 |
| ... | | | | | |
| Dec | 113,554 | 77,285 | +47% | 1,311 | 1,301 |
| Total | 1,166,461 | 833,546 | +40% | 13,637 | 13,115 |

Revenue excludes cancelled and returned items.

> Create a short Q1 2024 report with action items and save it
Summary: Q1 2024 revenue $263,871 from 2,949 orders, +13.4% vs Q4 2023 ...
Key metrics / Insights / Action items: more paid search before Q2 (Search brings ~70% of revenue),
shift inventory to spring and summer categories, retention email for Q1 customers.
Saved as "Q1 2024 Performance Report".

> Delete the reports we made in this conversation

You are about to delete 1 report(s):
  #1  Q1 2024 Performance Report  2026-12-11
Type yes to delete, anything else to cancel:
```

Brand access, same question as a manager:

```
> python chat.py --user alice
> Show revenue by brand
True Religion $139,392 (699 items, avg $199), Levi's $59,511 (1,171 items, avg $51),
Calvin Klein Jeans $36,327 (585 items, avg $62). True Religion leads because of the higher price point.
```

Only alice's 3 brands come back, the SQL was rewritten before it ran.

During this run the free tier limit of the main model (20 requests per day) was hit on the third question and the CLI crashed.
That is why the fallback model, the friendly error handling and the schema in the prompt (one LLM call less per question) were added the same evening.

## Observability

Every question is written as one JSON line to `traces/YYYY-MM-DD.jsonl` (`TRACE_DIR`):
user, question, answer, every step (LLM call with model, tokens and time, tool call with SQL and status), total latency,
tokens, estimated cost and errors. Emails and phone numbers are removed before writing.
Cost uses paid tier prices from `config/prices.yaml` (on the free tier you pay nothing, it shows what it would cost).

`/trace` in the chat shows the steps of the last question. Summary over all traces:

```
python -m scripts.trace_stats
```

It prints turns, latency p50/p95, LLM calls per turn, tokens, cost, SQL failure rate, blocked queries and model errors.
