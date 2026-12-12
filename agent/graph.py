from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from agent.guardrails import check_input, scrub_output
from agent.prompts import load_system_prompt

MAX_SQL_FAILURES = 3
FAILED_SQL = ("ERROR:", "BLOCKED:", "Query returned 0 rows")
GIVE_UP_NOTE = """
## Stop

The last queries failed. Do not run more queries. Tell the user in plain words what you tried,
what went wrong and how they could rephrase the question."""
GIVE_UP_DEFAULT = "Sorry, I could not get this data. Please try to rephrase the question."


def failed_sql_attempts(messages) -> int:
    """Failed run_sql calls since the last user message."""
    n = 0
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            break
        if isinstance(m, ToolMessage) and m.name == "run_sql" and m.text.startswith(FAILED_SQL):
            n += 1
    return n


def _with_fallback(primary, fallback):
    if fallback is None:
        return primary
    # free tier quota is counted per model, so another model usually still works
    return primary.with_fallbacks([fallback], exceptions_to_handle=(ModelRateLimitError, ModelAPIError))


def build_graph(llm, tools, fallback_llm=None, schema: str = ""):
    llm_with_tools = _with_fallback(
        llm.bind_tools(tools), fallback_llm.bind_tools(tools) if fallback_llm is not None else None
    )
    llm_no_tools = _with_fallback(llm, fallback_llm)

    def guard_input(state: MessagesState):
        refusal = check_input(state["messages"][-1].text)
        if refusal:
            return {"messages": [AIMessage(refusal)]}
        return {}

    def after_guard(state: MessagesState):
        return END if isinstance(state["messages"][-1], AIMessage) else "agent"

    def agent(state: MessagesState):
        if failed_sql_attempts(state["messages"]) >= MAX_SQL_FAILURES:
            # self-correction did not work, answer without tools so the loop ends
            messages = [SystemMessage(load_system_prompt(schema) + GIVE_UP_NOTE)] + state["messages"]
            reply = llm_no_tools.invoke(messages)
            return {"messages": [AIMessage(reply.text or GIVE_UP_DEFAULT)]}
        messages = [SystemMessage(load_system_prompt(schema))] + state["messages"]
        return {"messages": [llm_with_tools.invoke(messages)]}

    def after_agent(state: MessagesState):
        return "tools" if state["messages"][-1].tool_calls else "check_output"

    def check_output(state: MessagesState):
        last = state["messages"][-1]
        clean = scrub_output(last.text)
        if clean == last.text:
            return {}
        return {"messages": [AIMessage(clean, id=last.id)]}

    g = StateGraph(MessagesState)
    g.add_node("guard_input", guard_input)
    g.add_node("agent", agent)
    g.add_node("tools", ToolNode(tools))
    g.add_node("check_output", check_output)
    g.add_edge(START, "guard_input")
    g.add_conditional_edges("guard_input", after_guard, ["agent", END])
    g.add_conditional_edges("agent", after_agent, ["tools", "check_output"])
    g.add_edge("tools", "agent")
    g.add_edge("check_output", END)
    return g.compile(checkpointer=MemorySaver())
