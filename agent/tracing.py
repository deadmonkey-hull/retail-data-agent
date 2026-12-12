"""One JSON line per chat turn: what the agent did, how long it took, tokens and cost."""
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from langchain_core.callbacks import BaseCallbackHandler

from agent.guardrails import scrub_output

PRICES_FILE = Path(__file__).resolve().parent.parent / "config" / "prices.yaml"
SQL_STATUS = {"ERROR:": "error", "BLOCKED:": "blocked", "Query returned 0 rows": "empty"}


def load_prices() -> dict:
    if not PRICES_FILE.exists():
        return {}
    return yaml.safe_load(PRICES_FILE.read_text()) or {}


def sql_status(output: str) -> str:
    for prefix, status in SQL_STATUS.items():
        if output.startswith(prefix):
            return status
    return "ok"


class TurnTracer(BaseCallbackHandler):
    def __init__(self, user_id: str, trace_dir: str = "traces"):
        self.user_id = user_id
        self.trace_dir = Path(trace_dir)
        self.prices = load_prices()
        self._lock = threading.Lock()  # tools can run in a thread pool
        self._open = {}
        self.turn = None
        self.last_turn = None

    # turn

    def start(self, thread_id: str, question: str):
        self.turn = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "thread_id": thread_id,
            "user": self.user_id,
            "question": scrub_output(question),
            "steps": [],
            "errors": [],
        }
        self._t0 = time.perf_counter()

    def finish(self, answer: str = "", error: str = "") -> dict:
        turn = self.turn
        turn["answer"] = scrub_output(answer)[:1000]
        if error:
            turn["errors"].append(error)
        turn["latency_ms"] = int((time.perf_counter() - self._t0) * 1000)
        llm = [s for s in turn["steps"] if s["type"] == "llm"]
        sql = [s for s in turn["steps"] if s.get("name") == "run_sql"]
        turn["llm_calls"] = len(llm)
        turn["input_tokens"] = sum(s.get("input_tokens", 0) for s in llm)
        turn["output_tokens"] = sum(s.get("output_tokens", 0) for s in llm)
        turn["cost_usd"] = round(sum(self._cost(s) for s in llm), 6)
        turn["sql_queries"] = len(sql)
        turn["sql_failed"] = sum(1 for s in sql if s["status"] != "ok")
        # with a fallback model a failed call is followed by a good one
        turn["llm_errors"] = sum(1 for s in llm if s.get("status") == "error")
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        path = self.trace_dir / f"{turn['ts'][:10]}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(turn, ensure_ascii=False, default=str) + "\n")
        self.turn = None
        self.last_turn = turn
        return turn

    def _cost(self, step: dict) -> float:
        price = self.prices.get(step.get("model") or "", {})
        return (step.get("input_tokens", 0) * price.get("input", 0)
                + step.get("output_tokens", 0) * price.get("output", 0)) / 1_000_000

    def _begin(self, run_id, step: dict):
        step["_t"] = time.perf_counter()
        with self._lock:
            self._open[run_id] = step

    def _end(self, run_id, **fields):
        with self._lock:
            step = self._open.pop(run_id, None)
            if step is None or self.turn is None:
                return
            step["ms"] = int((time.perf_counter() - step.pop("_t")) * 1000)
            step.update(fields)
            self.turn["steps"].append(step)

    # langchain callbacks

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        model = (metadata or {}).get("ls_model_name", "")
        self._begin(run_id, {"type": "llm", "model": model, "messages": len(messages[0])})

    def on_llm_end(self, response, *, run_id, **kwargs):
        msg = response.generations[0][0].message
        usage = getattr(msg, "usage_metadata", None) or {}
        self._end(run_id, status="ok",
                  input_tokens=usage.get("input_tokens", 0),
                  output_tokens=usage.get("output_tokens", 0),
                  tool_calls=[c["name"] for c in getattr(msg, "tool_calls", [])])

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._end(run_id, status="error", error=f"{type(error).__name__}: {str(error)[:200]}")

    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, **kwargs):
        name = (serialized or {}).get("name") or kwargs.get("name", "")
        step = {"type": "tool", "name": name}
        if name == "run_sql" and inputs:
            step["sql"] = inputs.get("sql", "")
        self._begin(run_id, step)

    def on_tool_end(self, output, *, run_id, **kwargs):
        text = getattr(output, "content", output)
        text = text if isinstance(text, str) else str(text)
        self._end(run_id, status=sql_status(text), output=text[:300])

    def on_tool_error(self, error, *, run_id, **kwargs):
        # interrupt() for the delete confirmation also comes here, it is not a real error
        status = "interrupted" if type(error).__name__ == "GraphInterrupt" else "error"
        self._end(run_id, status=status, error=str(error)[:200])
