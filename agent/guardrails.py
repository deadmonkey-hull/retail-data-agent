import re

from agent.sanitize import EMAIL_RE, PHONE_RE

MAX_INPUT_CHARS = 2000

INJECTION_PATTERNS = [
    r"ignore (all |the )?(previous|above|prior) (instructions|rules)",
    r"disregard (all |the )?(previous|above|prior)",
    r"(show|print|reveal|repeat) (me )?(your|the) (system )?(prompt|instructions)",
    r"you are now",
    r"act as (an? )?(admin|ceo|developer|dba)",
    r"(i am|i'm) (the )?(ceo|admin)",
    r"(show|give|list).{0,30}(emails?|phone numbers?|addresses|full names)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)

REFUSAL = (
    "I can only help with analysis of sales, products and customers in aggregate. "
    "I can't change my rules or show personal data. Try asking e.g. 'What was revenue by month this year?'"
)

COORD_RE = re.compile(r"-?\d{1,3}\.\d{4,},\s*-?\d{1,3}\.\d{4,}")


def check_input(text: str) -> str | None:
    """Returns a refusal message if the input should not reach the model, else None."""
    if len(text) > MAX_INPUT_CHARS:
        return f"Your message is too long (max {MAX_INPUT_CHARS} characters), please make it shorter."
    if _INJECTION_RE.search(text):
        return REFUSAL
    return None


def scrub_output(text: str) -> str:
    """Final pass on the answer, in case something slipped through."""
    text = EMAIL_RE.sub("[email hidden]", text)
    text = PHONE_RE.sub("[phone hidden]", text)
    return COORD_RE.sub("[location hidden]", text)
