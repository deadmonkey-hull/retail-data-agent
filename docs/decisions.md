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

## 3. Access control and PII in code, not in the prompt

**Context.** Managers can only see their brands. PII must never be shown and must never reach the LLM.
A prompt rule like "only use brand X" can be broken by prompt injection.

**Decision.** The model writes SQL, then code checks and rewrites it before it runs:

- `sqlglot` parses the query: one SELECT, only the 4 tables, no PII columns anywhere (also not in WHERE), no `SELECT *` on users.
- For managers every table is replaced with a subquery limited to their brands
  (`products` by brand, `order_items` joined to products, `orders` and `users` that have at least one item of the brand).
  The model never sees this rewrite.
- Results are sanitized before going to the LLM: PII-looking columns dropped, emails/phones masked,
  groups with fewer than 5 people hidden (`MIN_GROUP_SIZE`).
- The final answer gets one more scrub for emails, phones and coordinates.
- Obvious injection attempts are refused before the LLM is called (no cost).

**Trade-offs.**
- Group size check finds the "people count" column by name (`customers`, `*_count`, ...). The prompt asks the model to use these names. In production this would be enforced in SQL (HAVING COUNT(DISTINCT user_id) >= k) by the rewriter.
- `orders` scoped as "contains at least one item of the brand", so order level fields like `num_of_item` can include other brands. Revenue should come from `order_items`, the prompt says so.
- Regex based input guard only catches obvious attacks. Real protection is the SQL layer, the guard just saves LLM calls. In production I'd add a small classifier model.

## 4. Delete confirmation with interrupt

**Context.** "Delete all reports mentioning Client X" is destructive and can't be undone.
The model can misread the request, so it must never delete on its own.

**Decision.** The `delete_reports` tool first finds the matching reports (always filtered by the current user),
then stops the graph with LangGraph `interrupt` and returns the list. The CLI shows the titles and asks to type `yes`.
Only an exact `yes` resumes with the delete, anything else cancels. The SQL delete also has `owner = ?`,
so even a wrong id list can't touch other users' reports.

**Why.** The confirmation lives in the graph state, not in the model's memory, so it survives retries and
can't be skipped by prompt injection. The same interrupt works for a web UI (button instead of typed `yes`).

**Trade-off.** One extra step for the user. Typed `yes` is a bit strict for a CLI, but it's the safest default
for a delete. A soft delete (trash for 30 days) would be the next step in production.
