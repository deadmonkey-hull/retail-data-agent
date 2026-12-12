"""Summary of the chat traces: python -m scripts.trace_stats [trace_dir]"""
import json
import sys
from pathlib import Path

import pandas as pd


def load(trace_dir: str) -> pd.DataFrame:
    rows = []
    for path in sorted(Path(trace_dir).glob("*.jsonl")):
        rows += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return pd.DataFrame(rows)


def summary(df: pd.DataFrame) -> dict:
    blocked = sum(1 for steps in df["steps"] for s in steps if s.get("status") == "blocked")
    return {
        "turns": len(df),
        "users": df["user"].nunique(),
        "latency p50 (s)": round(df["latency_ms"].median() / 1000, 1),
        "latency p95 (s)": round(df["latency_ms"].quantile(0.95) / 1000, 1),
        "llm calls per turn": round(df["llm_calls"].mean(), 1),
        "tokens in / out": f"{df['input_tokens'].sum()} / {df['output_tokens'].sum()}",
        "cost total ($)": round(df["cost_usd"].sum(), 4),
        "cost per turn ($)": round(df["cost_usd"].mean(), 4),
        "sql queries": int(df["sql_queries"].sum()),
        "sql failed (%)": round(100 * df["sql_failed"].sum() / max(df["sql_queries"].sum(), 1), 1),
        "blocked queries": blocked,
        "llm errors (fallback)": int(df["llm_errors"].sum()),
        "turns with errors": int((df["errors"].str.len() > 0).sum()),
    }


def main():
    trace_dir = sys.argv[1] if len(sys.argv) > 1 else "traces"
    df = load(trace_dir)
    if df.empty:
        print(f"no traces in {trace_dir}/")
        return
    for k, v in summary(df).items():
        print(f"{k:<24}{v}")


if __name__ == "__main__":
    main()
