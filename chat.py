import argparse
import logging
import uuid

from langchain_core.messages import HumanMessage
from rich.console import Console
from rich.markdown import Markdown

from agent.access import AccessError, get_user
from agent.bq import BigQueryRunner
from agent.config import get_settings
from agent.graph import build_graph
from agent.llm import get_llm
from agent.reports import ReportStore
from agent.tools import make_tools

console = Console()

HELP = """Commands:
  /reset  start a new conversation
  /help   show this message
  exit    quit
"""


def new_thread():
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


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
    bq = BigQueryRunner(settings.gcp_project, settings.max_bytes_billed)
    graph = build_graph(get_llm(settings), make_tools(bq, user, ReportStore()))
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
        if question == "/reset":
            config = new_thread()
            console.print("[dim]New conversation started.[/dim]")
            continue

        with console.status("thinking..."):
            result = graph.invoke({"messages": [HumanMessage(question)]}, config)
        # gemini can return content as a list of parts, .text joins them
        console.print(Markdown(result["messages"][-1].text))


if __name__ == "__main__":
    main()
