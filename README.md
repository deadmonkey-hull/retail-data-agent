# retail-data-agent

Chat agent for data analysis on the `bigquery-public-data.thelook_ecommerce` dataset.
Executives ask questions in plain English, the agent writes SQL, runs it on BigQuery and explains the result.

Work in progress.

## Setup

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill `.env` and authenticate to GCP:

```
gcloud auth application-default login
```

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
