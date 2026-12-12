from pathlib import Path

from agent.config import DATASET

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_system_prompt(schema: str = "") -> str:
    # read on every call so the prompt can be changed without restarting
    text = (PROMPTS_DIR / "system.md").read_text()
    return text.replace("{dataset}", DATASET).replace("{schema}", schema or "(use get_schema)")
