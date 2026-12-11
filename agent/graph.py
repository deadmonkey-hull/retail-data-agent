from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from agent.guardrails import check_input, scrub_output
from agent.prompts import load_system_prompt


def build_graph(llm, tools, fallback_llm=None):
    llm_with_tools = llm.bind_tools(tools)
    if fallback_llm is not None:
        # free tier quota is counted per model, so another model usually still works
        llm_with_tools = llm_with_tools.with_fallbacks(
            [fallback_llm.bind_tools(tools)],
            exceptions_to_handle=(ModelRateLimitError, ModelAPIError),
        )

    def guard_input(state: MessagesState):
        refusal = check_input(state["messages"][-1].text)
        if refusal:
            return {"messages": [AIMessage(refusal)]}
        return {}

    def after_guard(state: MessagesState):
        return END if isinstance(state["messages"][-1], AIMessage) else "agent"

    def agent(state: MessagesState):
        messages = [SystemMessage(load_system_prompt())] + state["messages"]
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
