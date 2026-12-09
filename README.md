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
Inside the chat: `/reset` starts a new conversation, `/help` shows commands, `exit` quits.
