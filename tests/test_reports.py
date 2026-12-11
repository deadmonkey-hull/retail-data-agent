from langchain_core.messages import AIMessage, HumanMessage

from agent.access import UserAccess
from agent.graph import build_graph
from agent.reports import ReportStore
from agent.tools import make_tools
from tests.test_graph import FakeBQ, FakeLLM


def test_store_filters_by_owner():
    s = ReportStore(":memory:")
    s.save("alice", "c1", "Q1 denim", "revenue up")
    s.save("bob", "c2", "Q1 outdoor", "revenue down")
    assert [r.title for r in s.find("alice")] == ["Q1 denim"]
    assert s.find("alice", text="outdoor") == []


def test_find_by_conversation_and_text():
    s = ReportStore(":memory:")
    s.save("alice", "c1", "Client X review", "...")
    s.save("alice", "c2", "Monthly", "mentions Client X too")
    s.save("alice", "c2", "Other", "nothing")
    assert len(s.find("alice", text="Client X")) == 2
    assert [r.title for r in s.find("alice", conversation_id="c2")] == ["Monthly", "Other"]


def test_agent_saves_report_with_conversation_id():
    store = ReportStore(":memory:")
    llm = FakeLLM(responses=[
        AIMessage("", tool_calls=[{"name": "save_report", "args": {"title": "Q1", "body": "Summary..."}, "id": "c1"}]),
        AIMessage("Saved."),
    ])
    user = UserAccess("alice", "Alice", "manager", ["Levi's"])
    graph = build_graph(llm, make_tools(FakeBQ(), user, store))
    graph.invoke({"messages": [HumanMessage("save it")]}, {"configurable": {"thread_id": "conv-42"}})
    saved = store.find("alice")
    assert len(saved) == 1 and saved[0].conversation_id == "conv-42"
