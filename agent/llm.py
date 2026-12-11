from langchain_google_genai import ChatGoogleGenerativeAI

from agent.config import Settings


def get_llm(settings: Settings, model: str | None = None) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model or settings.model,
        google_api_key=settings.google_api_key,
        # default is 6 retries, on a daily quota they only waste time
        max_retries=2,
    )


def get_fallback_llm(settings: Settings) -> ChatGoogleGenerativeAI | None:
    if not settings.fallback_model or settings.fallback_model == settings.model:
        return None
    return get_llm(settings, settings.fallback_model)
