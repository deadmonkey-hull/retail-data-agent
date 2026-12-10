import os
import re

import pandas as pd

from agent.sql_guard import PII_COLUMNS

MIN_GROUP_SIZE = int(os.getenv("MIN_GROUP_SIZE", 5))

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

# column names that usually mean "how many people are in this group"
COUNT_NAMES = {"n", "cnt", "count", "users", "customers", "buyers", "people"}
COUNT_SUFFIXES = ("_count", "_cnt", "_users", "_customers", "_buyers")
COUNT_PREFIXES = ("num_", "n_")


def _is_people_count(col: str) -> bool:
    c = col.lower()
    return c in COUNT_NAMES or c.endswith(COUNT_SUFFIXES) or c.startswith(COUNT_PREFIXES)


def _mask_text(value):
    if not isinstance(value, str):
        return value
    value = EMAIL_RE.sub("[email hidden]", value)
    return PHONE_RE.sub("[phone hidden]", value)


def sanitize_result(df: pd.DataFrame, min_group_size: int = MIN_GROUP_SIZE) -> tuple[pd.DataFrame, list[str]]:
    """Last check on query results before they go to the LLM.

    The SQL guard already blocks PII columns, this is a second layer:
    - drop any column that still looks like PII
    - mask emails / phone numbers inside text values
    - hide groups with fewer than `min_group_size` people
    """
    notes = []
    df = df.copy()

    pii = [c for c in df.columns if c.lower() in PII_COLUMNS]
    if pii:
        df = df.drop(columns=pii)
        notes.append(f"removed personal data columns: {', '.join(pii)}")

    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].map(_mask_text)

    count_cols = [c for c in df.columns if _is_people_count(c) and pd.api.types.is_numeric_dtype(df[c])]
    if count_cols and len(df.columns) > len(count_cols):
        small = (df[count_cols] < min_group_size).any(axis=1)
        if small.any():
            notes.append(f"{int(small.sum())} group(s) hidden because they have fewer than {min_group_size} people")
            df = df[~small]

    return df, notes
