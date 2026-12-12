import argparse
import logging
import os
import uuid

from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from agent.access import AccessError, get_user
from agent.bq import BigQueryRunner
from agent.config import get_settings
from agent.graph import build_graph
from agent.llm import get_fallback_llm, get_llm
from agent.reports import ReportStore
from agent.tools import make_tools, short_error
from agent.tracing import TurnTracer

console = Console()

HELP = """Commands:
  /reset    start a new conversation
  /reports  list your saved reports
  /trace    show what the agent did for the last question
  /help     show this message
  exit      quit
"""


def confirm_delete(payload: dict) -> str:
    console.print(f"\n[bold red]You are about to delete {payload['count']} report(s):[/bold red]")
    for r in payload["reports"][:20]:
        console.print(f"  #{r['id']}  {r['title']}  [dim]{r['created_at'][:10]}[/dim]")
    if payload["count"] > 20:
        console.print(f"  ... and {payload['count'] - 20} more")
    answer = console.input("Type [bold]yes[/bold] to delete, anything else to cancel: ")
    return answer.strip()


def ask(graph, question: str, config: dict, tracer: TurnTracer) -> dict:
    tracer.start(config["configurable"]["thread_id"], question)
    config = {**config, "callbacks": [tracer]}
    try:
        with console.status("thinking..."):
            result = graph.invoke({"messages": [HumanMessage(question)]}, config)
        # destructive actions stop the graph and wait for the user
        while result.get("__interrupt__"):
            answer = confirm_delete(result["__interrupt__"][0].value)
            with console.status("thinking..."):
                result = graph.invoke(Command(resume=answer), config)
    except Exception as e:
        tracer.finish(error=f"{type(e).__name__}: {str(e)[:200]}")
        raise
    tracer.finish(answer=result["messages"][-1].text)
    return result


def show_trace(turn: dict | None):
    if not turn:
        console.print("[dim]Nothing to show yet.[/dim]")
        return
    table = Table("step", "what", "status", "ms", "tokens in/out")
    for i, s in enumerate(turn["steps"], 1):
        if s["type"] == "llm":
            what = s["model"] + (f" -> {', '.join(s['tool_calls'])}" if s.get("tool_calls") else "")
            tokens = f"{s.get('input_tokens', 0)}/{s.get('output_tokens', 0)}"
        else:
            what = s["name"] + (f": {' '.join(s['sql'].split())[:80]}" if s.get("sql") else "")
            tokens = ""
        table.add_row(str(i), what, s.get("status", ""), str(s.get("ms", "")), tokens)
    console.print(table)
    console.print(f"total {turn['latency_ms']} ms, {turn['llm_calls']} llm calls, "
                  f"{turn['input_tokens']}/{turn['output_tokens']} tokens, ~${turn['cost_usd']:.4f}, "
                  f"{turn['sql_queries']} queries ({turn['sql_failed']} failed)")
    for e in turn["errors"]:
        console.print(f"[red]{e}[/red]")


def new_thread():
    # recursion_limit stops a runaway tool loop if something goes wrong
    return {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 40}


def main():
    parser = argparse.ArgumentParser(description="Chat with the retail data agent")
    parser.add_argument("--user", required=True, help="user id from config/access.yaml")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO if args.debug else logging.WARNING)

    try:
        user = get_user(args.user)
    except AccessError as e:
        print(e)
        return

    settings = get_settings()
    if not settings.google_api_key:
        print("GOOGLE_API_KEY is empty. Create a key in Google AI Studio and put it in .env")
        return
    try:
        bq = BigQueryRunner(settings.gcp_project, settings.max_bytes_billed)
        # schema goes into the prompt once, so the model does not spend a call on it
        schema = bq.describe_dataset()
    except DefaultCredentialsError:
        print("No Google Cloud credentials. Run: gcloud auth application-default login")
        return
    except OSError as e:
        print(f"{e}\nSet GCP_PROJECT_ID in .env")
        return
    except GoogleAPICallError as e:
        print(f"Can't read the dataset from BigQuery: {short_error(e)}")
        return

    reports = ReportStore()
    tracer = TurnTracer(user.user_id, os.getenv("TRACE_DIR", "traces"))
    graph = build_graph(get_llm(settings), make_tools(bq, user, reports), get_fallback_llm(settings), schema)
    config = new_thread()

    console.print(f"[bold]Hi {user.name}![/bold] Ask me about sales, customers or products. Type /help for commands.")
    while True:
        try:
            question = console.input("\n[bold cyan]> [/bold cyan]").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            break
        if question == "/help":
            console.print(HELP)
            continue
        if question == "/reports":
            saved = reports.find(user.user_id)
            if not saved:
                console.print("[dim]No saved reports yet.[/dim]")
            for r in saved:
                console.print(f"#{r.id}  {r.title}  [dim]{r.created_at[:16]}[/dim]")
            continue
        if question == "/trace":
            show_trace(tracer.last_turn)
            continue
        if question == "/reset":
            config = new_thread()
            console.print("[dim]New conversation started.[/dim]")
            continue

        try:
            result = ask(graph, question, config, tracer)
        except ModelRateLimitError:
            console.print("[yellow]Gemini quota is used up for now (free tier has a daily limit per model). "
                          "Try again later or set another GEMINI_MODEL in .env.[/yellow]")
            continue
        except Exception as e:
            logging.getLogger(__name__).exception("turn failed")
            console.print(f"[red]Something went wrong: {type(e).__name__}: {str(e)[:200]}[/red]\n"
                          "[dim]Try again, rephrase the question or use /reset.[/dim]")
            continue
        # gemini can return content as a list of parts, .text joins them
        console.print(Markdown(result["messages"][-1].text))


if __name__ == "__main__":
    main()
