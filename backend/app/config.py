import os
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SECRET = Path.home() / ".config/medium-that-isnt-slop/shared-secret"
MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
DATABASE = os.getenv("DATABASE_URL", "postgresql:///mtis")
BASE = os.getenv("PUBLIC_BASE_URL", "http://192.168.1.171:8787").rstrip("/")


@lru_cache
def secret():
    value = (
        os.getenv("SHARED_SECRET")
        or Path(os.getenv("SHARED_SECRET_FILE", DEFAULT_SECRET)).expanduser().read_text().strip()
    )
    if not value or not value.isascii() or any(c.isspace() for c in value):
        raise RuntimeError("Configure a nonempty ASCII bearer secret without whitespace")
    return value
