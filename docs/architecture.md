# Production architecture (HLD)

The prototype is a CLI on one machine. This is how I would run it for the whole company.
AWS is the main cloud (the client prefers it), the data stays in BigQuery where it already is.

```mermaid
flowchart LR
    subgraph Clients
        WEB[Web app / Slack bot]
    end

    subgraph AWS
        IDP[Cognito or company SSO<br/>issues JWT with role and brands]
        ALB[API Gateway / ALB]
        subgraph ECS[ECS Fargate]
            API[Agent API<br/>FastAPI + LangGraph]
            WORK[Workers<br/>learning loop, evals]
            LF[Langfuse]
        end
        RDS[(RDS Postgres + pgvector<br/>checkpoints, reports, feedback,<br/>golden bucket, prompts, access)]
        S3[(S3<br/>trace archive, exports, eval sets)]
        SM[Secrets Manager]
        CW[CloudWatch<br/>metrics and alarms]
        BR[Bedrock<br/>fallback LLM]
    end

    subgraph GCP
        GEM[Gemini API<br/>main LLM]
        BQ[(BigQuery<br/>thelook_ecommerce<br/>authorized views without PII)]
    end

    WEB -- login --> IDP
    WEB -- question + JWT --> ALB --> API
    API -- verify JWT --> IDP
    API --> GEM
    API -. 429 / 5xx .-> BR
    API -- checked SQL --> BQ
    API --> RDS
    API --> LF
    API --> CW
    API --> SM
    WORK --> RDS
    WORK --> BQ
    WORK --> GEM
    LF --> S3
```

## Components

| Component | What it does | Why this choice |
|---|---|---|
| Agent API on ECS Fargate | The same LangGraph graph as the prototype behind a FastAPI endpoint (streaming answers). Stateless, scales on CPU and request count. | Long running requests (30-60 s with several LLM calls) fit containers better than Lambda. No servers to manage. |
| Cognito / company SSO | Login, issues a JWT with `role` and `brands` claims. | The agent never trusts a user id from the request body, only signed claims. |
| RDS Postgres + pgvector | Conversation checkpoints (LangGraph Postgres saver), saved reports, feedback, Golden Bucket trios with embeddings, prompt versions, access table. | One database for everything at this scale. pgvector is enough for a few thousand examples, no separate vector DB to run. |
| BigQuery | Source data, read only. The agent's service account only sees authorized views without PII columns. | Data is already there, moving it means an ETL job to maintain. Results are small aggregates, so cross-cloud traffic is cheap. |
| GCP access from AWS | Workload Identity Federation: the ECS task role gets short lived GCP credentials. | No long lived service account keys. |
| Gemini (main) + Bedrock (fallback) | Gemini as asked in the task. On 429/5xx the call goes to a model on Bedrock. | Two providers, so one outage doesn't stop the product. |
| Langfuse (self-hosted) + CloudWatch | Traces per turn, prompt management, eval scores. Metrics and alarms in CloudWatch. | Same callback approach as the prototype JSONL traces. Self-hosted keeps data inside our account. |
| Workers | Scheduled ECS tasks: Golden Bucket candidates and checks, nightly evaluation run, trace export to S3. | Heavy work out of the request path. |
| Secrets Manager | Gemini key, Langfuse keys. | |

## Request flow

1. The user asks a question in the web app. The request carries the JWT.
2. The API checks the JWT signature and expiry and builds the user context from the claims: `role` (admin or manager) and `brands`. This replaces the `--user` flag of the prototype.
3. Input guard, then the agent loop: the model gets the schema, relevant Golden Bucket examples and the active persona prompt.
4. Every SQL goes through the same guard as in the prototype: parse, block PII columns, rewrite tables to the user's brands, dry run with a byte limit. Then it runs on the authorized views.
5. Results are sanitized (PII columns dropped, small groups hidden) before the model sees them.
6. The answer goes through the output scrub and is streamed back. The turn is traced to Langfuse.
7. Destructive actions (deleting reports) pause the graph. The web app shows a confirm dialog and resumes the graph with the user's answer.

## Access control from JWT claims

```json
{"sub": "u-123", "role": "manager", "brands": ["Levi's", "Calvin Klein Jeans"], "exp": 1765900000}
```

The agent builds `UserAccess(user_id=sub, role, brands)` from these claims, exactly the object the prototype builds from `config/access.yaml`.
Everything after that (SQL rewrite, report ownership) is the same code. Brand lists can be long, so the token can also carry
a group id and the API resolves brands from the access table in Postgres (cached for a few minutes).

Two layers protect the data: the SQL rewrite in the agent and the BigQuery authorized views. A bug in one layer still doesn't expose PII.
