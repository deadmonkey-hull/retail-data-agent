import json

from langchain_core.messages import AIMessage, HumanMessage

from agent.access import UserAccess
from agent.graph import build_graph
from agent.reports import ReportStore
from agent.tools import make_tools
from agent.tracing import TurnTracer, sql_status
from tests.test_graph import BrokenBQ, FakeBQ, FakeLLM


def run_turn(bq, responses, tracer, question="revenue by month"):
    llm = FakeLLM(responses=responses)
    graph = build_graph(llm, make_tools(bq, UserAccess("ceo", "CEO", "admin"), ReportStore(":memory:")))
    tracer.start("t1", question)
    out = graph.invoke({"messages": [HumanMessage(question)]},
                       {"configurable": {"thread_id": "t1"}, "callbacks": [tracer]})
    return tracer.finish(answer=out["messages"][-1].text)


def test_turn_is_written_as_one_json_line(tmp_path):
    tracer = TurnTracer("ceo", str(tmp_path))
    turn = run_turn(FakeBQ(), [
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "SELECT 1 AS x"}, "id": "c1"}]),
        AIMessage("Revenue was 1234.5"),
    ], tracer)
    lines = list(tmp_path.glob("*.jsonl"))[0].read_text().splitlines()
    assert len(lines) == 1
    saved = json.loads(lines[0])
    assert saved["user"] == "ceo"
    assert saved["llm_calls"] == 2
    assert saved["sql_queries"] == 1 and saved["sql_failed"] == 0
    assert [s["type"] for s in saved["steps"]] == ["llm", "tool", "llm"]
    assert saved["steps"][1]["sql"] == "SELECT 1 AS x"
    assert turn["answer"] == "Revenue was 1234.5"


def test_failed_sql_is_counted(tmp_path):
    tracer = TurnTracer("ceo", str(tmp_path))
    turn = run_turn(BrokenBQ(), [
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "SELECT revenue"}, "id": "c1"}]),
        AIMessage("Sorry"),
    ], tracer)
    assert turn["sql_failed"] == 1
    assert turn["steps"][1]["status"] == "error"


def test_pii_is_not_logged(tmp_path):
    tracer = TurnTracer("ceo", str(tmp_path))
    turn = run_turn(FakeBQ(), [AIMessage("ok")], tracer, question="orders of john.smith@example.com")
    assert "john.smith@example.com" not in json.dumps(turn)


def test_cost_from_price_table(tmp_path):
    tracer = TurnTracer("ceo", str(tmp_path))
    tracer.prices = {"m": {"input": 1.0, "output": 2.0}}
    assert tracer._cost({"model": "m", "input_tokens": 1_000_000, "output_tokens": 500_000}) == 2.0
    assert tracer._cost({"model": "unknown", "input_tokens": 10}) == 0


def test_sql_status():
    assert sql_status("BLOCKED: pii") == "blocked"
    assert sql_status("Query returned 0 rows. Check...") == "empty"
    assert sql_status("| x |") == "ok"


def test_stats_summary(tmp_path):
    from scripts.trace_stats import load, summary
    tracer = TurnTracer("ceo", str(tmp_path))
    run_turn(FakeBQ(), [
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "SELECT 1 AS x"}, "id": "c1"}]),
        AIMessage("ok"),
    ], tracer)
    run_turn(BrokenBQ(), [
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "SELECT revenue"}, "id": "c2"}]),
        AIMessage("Sorry"),
    ], tracer)
    s = summary(load(str(tmp_path)))
    assert s["turns"] == 2
    assert s["sql queries"] == 2
    assert s["sql failed (%)"] == 50.0
