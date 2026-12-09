import argparse
import logging
import uuid

from langchain_core.messages import HumanMessage

from agent.access import AccessError, get_user
from agent.bq import BigQueryRunner
from agent.config import get_settings
from agent.graph import build_graph
from agent.llm import get_llm
from agent.tools import make_tools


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
    graph = build_graph(get_llm(settings), make_tools(bq))
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}

    print(f"Hi {user.name}! Ask me about sales, customers or products. Type 'exit' to quit.")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            break
        result = graph.invoke({"messages": [HumanMessage(question)]}, config)
        print("\n" + result["messages"][-1].content)


if __name__ == "__main__":
    main()
