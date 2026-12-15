"""Frozen ClauseTrace run configuration. One place, hashed into every run manifest."""
from __future__ import annotations

import hashlib
import json

ANSWER_MODEL = "google/gemini-3.1-flash-lite"  # via OpenRouter      # both arms, and graph extraction (parity)
EMBED_MODEL = "google/gemini-embedding-2"     # via OpenRouter        # vector baseline only
EMBED_DIMS = 768
CONTEXT_BUDGET_TOKENS = 1500                # retrieved-context budget, identical both arms
VECTOR_TOP_K = 40                           # candidates before budget packing
GRAPH_DEPTH = 3  # dev-tuned: hybrid seeds, depth3 recall 0.798 vs entity-only 0.603 (15-contract subset)
GRAPH_K = 20
TEMPERATURE = 0.0
MAX_OUTPUT_TOKENS = 512
SPEND_CAP_USD = 15.00                       # Jason-approved cap, 2026-12-14 (OpenRouter key limit $50)
# Published list prices per 1M tokens, checked 2026-12-14 (estimates, see providers.md)
PROVIDER = "openrouter"
PRICE_IN_PER_M = 0.25
PRICE_OUT_PER_M = 1.50
PRICE_EMBED_PER_M = 0.20
SELFGRAPH_VERSION = "0.3.0"
HYDRADB_IMAGE = "ghcr.io/hydra-db/hydradb:0.5.0"
HYDRADB_BOLT = "bolt://127.0.0.1:7687"
WIN_EVIDENCE_F1_DELTA = 0.03                # pre-registered win condition (GOAL.md)
WIN_MACRO_F1_TOLERANCE = 0.01


def config_dict() -> dict:
    return {k: v for k, v in sorted(globals().items())
            if k.isupper() and isinstance(v, (str, int, float))}


def config_hash() -> str:
    return hashlib.sha256(json.dumps(config_dict(), sort_keys=True).encode()).hexdigest()


def count_tokens(text: str) -> int:
    """Same counter for both arms. tiktoken cl100k if present, else chars/4."""
    try:
        import tiktoken
        return len(tiktoken.get_encoding("cl100k_base").encode(text))
    except Exception:
        return max(1, len(text) // 4)
