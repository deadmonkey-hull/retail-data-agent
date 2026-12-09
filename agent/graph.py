from langchain_core.messages import SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from agent.config import DATASET

SYSTEM_PROMPT = f"""You are a data analyst for a retail company. You help executives understand sales,
customers and product performance using the BigQuery dataset `{DATASET}`
(tables: orders, order_items, products, users).

- Look at the schema first if you are not sure about column names.
- Always use full table names like `{DATASET}.orders`.
- Revenue is SUM(order_items.sale_price) without Cancelled and Returned items.
- Explain the numbers in plain language, executives are not technical.
"""


def build_graph(llm, tools):
    llm_with_tools = llm.bind_tools(tools)

    def agent(state: MessagesState):
        messages = [SystemMessage(SYSTEM_PROMPT)] + state["messages"]
        return {"messages": [llm_with_tools.invoke(messages)]}

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(tools))
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", tools_condition)
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=MemorySaver())
