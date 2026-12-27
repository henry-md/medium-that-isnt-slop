import hashlib
import os
import re
from threading import Lock

import numpy as np

from .config import MODEL, ROOT

_lock = Lock()
_model = None


def load_model():
    global _model
    with _lock:
        if _model is None:
            from fastembed import TextEmbedding

            _model = TextEmbedding(MODEL, cache_dir=str(ROOT / ".models"), threads=2)
    return _model


def embed(text, *, query=False):
    if os.getenv("EMBED_FAKE") == "1":
        vector = np.zeros(384, dtype=np.float32)
        for word in set(re.findall(r"\w+", text.lower())) or {""}:
            vector[int(hashlib.sha256(word.encode()).hexdigest()[:8], 16) % 384] += 1
    else:
        prefix = "Represent this sentence for searching relevant passages: " if query else ""
        vector = next(load_model().embed([prefix + text]))
    if vector.shape != (384,):
        raise ValueError("Embedding model must output 384 dimensions")
    return vector / np.linalg.norm(vector)
