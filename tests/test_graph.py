import pandas as pd
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from agent.access import UserAccess
from agent.graph import build_graph
from agent.tools import make_tools


class FakeBQ:
    def __init__(self):
        self.queries = []

    def execute_query(self, sql):
        self.queries.append(sql)
        return pd.DataFrame({"month": ["2024-01"], "revenue": [1234.5]})


class FakeLLM(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_agent_calls_sql_and_answers():
    bq = FakeBQ()
    llm = FakeLLM(responses=[
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "SELECT 1 AS x"}, "id": "c1"}]),
        AIMessage("Revenue in January 2024 was 1234.5"),
    ])
    graph = build_graph(llm, make_tools(bq, UserAccess("ceo", "CEO", "admin")))
    out = graph.invoke({"messages": [HumanMessage("revenue by month")]},
                       {"configurable": {"thread_id": "t1"}})
    assert bq.queries == ["SELECT 1 AS x"]
    assert "1234.5" in out["messages"][-2].content
    assert out["messages"][-1].content.startswith("Revenue")


def test_blocked_query_is_not_executed():
    bq = FakeBQ()
    llm = FakeLLM(responses=[
        AIMessage("", tool_calls=[{"name": "run_sql", "args": {"sql": "DROP TABLE x"}, "id": "c1"}]),
        AIMessage("Sorry, I can only read data."),
    ])
    graph = build_graph(llm, make_tools(bq, UserAccess("ceo", "CEO", "admin")))
    out = graph.invoke({"messages": [HumanMessage("drop it")]}, {"configurable": {"thread_id": "t2"}})
    assert bq.queries == []
    assert out["messages"][-2].content.startswith("BLOCKED")
