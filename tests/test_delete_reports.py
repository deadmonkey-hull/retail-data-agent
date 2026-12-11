import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.types import Command

from agent.access import UserAccess
from agent.graph import build_graph
from agent.reports import ReportStore
from agent.tools import make_tools
from tests.test_graph import FakeBQ, FakeLLM

ALICE = UserAccess("alice", "Alice", "manager", ["Levi's"])


def delete_call(**args):
    return AIMessage("", tool_calls=[{"name": "delete_reports", "args": args, "id": "d1"}])


@pytest.fixture
def store():
    s = ReportStore(":memory:")
    s.save("alice", "conv-1", "Client X Q1", "...")
    s.save("alice", "conv-2", "Monthly", "mentions Client X")
    s.save("alice", "conv-2", "Other", "nothing here")
    s.save("bob", "conv-3", "Client X for bob", "...")
    return s


def run(store, first_call, answer):
    llm = FakeLLM(responses=[first_call, AIMessage("ok")])
    graph = build_graph(llm, make_tools(FakeBQ(), ALICE, store))
    cfg = {"configurable": {"thread_id": "conv-2"}}
    out = graph.invoke({"messages": [HumanMessage("delete")]}, cfg)
    return graph, cfg, out


def test_asks_before_deleting(store):
    _, _, out = run(store, delete_call(search="Client X"), None)
    payload = out["__interrupt__"][0].value
    assert payload["count"] == 2
    assert len(store.find("alice")) == 3  # nothing deleted yet


def test_yes_deletes_only_own_reports(store):
    graph, cfg, _ = run(store, delete_call(search="Client X"), None)
    graph.invoke(Command(resume="yes"), cfg)
    assert [r.title for r in store.find("alice")] == ["Other"]
    assert len(store.find("bob")) == 1


def test_anything_else_cancels(store):
    graph, cfg, _ = run(store, delete_call(search="Client X"), None)
    out = graph.invoke(Command(resume="ok sure"), cfg)
    assert len(store.find("alice")) == 3
    assert any("Nothing was deleted" in str(m.content) for m in out["messages"])


def test_this_conversation_scope(store):
    graph, cfg, out = run(store, delete_call(only_this_conversation=True), None)
    assert out["__interrupt__"][0].value["count"] == 2
    graph.invoke(Command(resume="yes"), cfg)
    assert [r.title for r in store.find("alice")] == ["Client X Q1"]


def test_no_matches_no_question(store):
    _, _, out = run(store, delete_call(search="nothing matches this"), None)
    assert "__interrupt__" not in out


def test_store_delete_checks_owner(store):
    bob_id = store.find("bob")[0].id
    assert store.delete("alice", [bob_id]) == 0
