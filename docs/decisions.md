# Decisions

Short log of design decisions and why I made them.

## 1. LangGraph for the agent

**Context.** The agent needs a tool loop (write SQL, run it, look at the result, maybe try again),
a confirmation step before deleting reports, and per-conversation memory.

**Decision.** LangGraph with an explicit graph (agent node + tool node), not a single prompt with function calling.

**Why.** I used LangGraph in production for support agents (ReAct, multi-agent, human-in-the-loop), so I know where it helps.
Here it gives: checkpointer for conversation memory, `interrupt` for the delete confirmation,
and a clear place to add the self-correction loop and guards as separate nodes.

**Trade-off.** One more dependency and some abstraction, a plain loop would be shorter for the very first version.

## 2. System prompt in a file

**Context.** The CEO wants to change the tone of reports often, without a deploy.

**Decision.** Prompt lives in `prompts/system.md` and is read on every turn.

**Why.** In the prototype editing the file is enough. In production the same idea moves to a prompt store
(DB table with versions or Langfuse prompt management), and the agent reads the active version at runtime.

**Trade-off.** Reading a file on every turn is a tiny overhead, not an issue at this scale.
