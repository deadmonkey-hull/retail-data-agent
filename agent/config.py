import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

DATASET = "bigquery-public-data.thelook_ecommerce"
TABLES = ["orders", "order_items", "products", "users"]


@dataclass
class Settings:
    google_api_key: str
    gcp_project: str | None
    max_bytes_billed: int
    model: str
    fallback_model: str


def get_settings() -> Settings:
    return Settings(
        google_api_key=os.getenv("GOOGLE_API_KEY", ""),
        gcp_project=os.getenv("GCP_PROJECT_ID") or None,
        max_bytes_billed=int(os.getenv("BQ_MAX_BYTES_BILLED", 2_000_000_000)),
        model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
    )
