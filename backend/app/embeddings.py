import hashlib
import os
import re
from threading import RLock

import numpy as np

from .config import MODEL, ROOT

_lock = RLock()
_model = None

# BGE asymmetric retrieval prefix (documents stay unprefixed).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def load_model():
    global _model
    with _lock:
        if _model is None:
            from fastembed import TextEmbedding

            _model = TextEmbedding(MODEL, cache_dir=str(ROOT / ".models"), threads=2)
        return _model


def embed(text, *, query=False):
    """Embed text with the local BGE model (or EMBED_FAKE=1 bag-of-words for tests).

    Loads the ONNX model once under a lock and reuses it. Query embeddings use the
    BGE retrieval prefix; article/tag/preference vectors do not. Always returns an
    L2-normalized float32 vector of length 384.
    """
    text = (text or "").strip()
    if os.getenv("EMBED_FAKE") == "1":
        # Bag-of-words stand-in: skip the long BGE prefix so tests keep word overlap.
        # Real-model tests cover the retrieval prefix.
        vector = np.zeros(384, dtype=np.float32)
        for word in set(re.findall(r"\w+", text.lower())) or {""}:
            vector[int(hashlib.sha256(word.encode()).hexdigest()[:8], 16) % 384] += 1.0
        if query:
            # Keep query vectors in a distinct orthant without diluting content words.
            vector[0] += 0.15
    else:
        payload = (QUERY_PREFIX + text) if query else text
        with _lock:
            vector = np.asarray(next(load_model().embed([payload])), dtype=np.float32)
    if vector.shape != (384,):
        raise ValueError("Embedding model must output 384 dimensions")
    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm == 0.0:
        raise ValueError("Embedding vector has zero length")
    return vector / norm
