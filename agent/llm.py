from langchain_google_genai import ChatGoogleGenerativeAI

from agent.config import Settings


def get_llm(settings: Settings) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=settings.model,
        google_api_key=settings.google_api_key,
        temperature=0,
    )
