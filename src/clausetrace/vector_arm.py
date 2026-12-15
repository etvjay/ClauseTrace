"""Vector RAG baseline arm (System A in OBJECTIVE.md section 4).

Embeds the exact same candidate span inventory the graph arm receives,
retrieves top-k spans by cosine similarity **within the selected contract
only**, and packs them under the same context-token budget via
``answer.pack_context``.  From there the shared answer layer
(``answer.answer_question``) is identical for both arms.

Embeddings come from ``gemini.embed_texts`` (pinned model/dims in
``config``) and are cached to an ``.npz`` keyed by a hash of the span
inventory, so a stale cache for different contracts/model is never
silently reused.  Gold annotations never enter this module:
``ContractInput`` has no field that could carry them.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from . import config, gemini
from .answer import context_token_count, pack_context
from .data import ContractInput, Hypothesis, SourceSpan


def inventory_hash(contracts: Sequence[ContractInput]) -> str:
    """Hash binding a cache to these contracts, spans, model, and dims."""
    payload = {
        "embed_model": config.EMBED_MODEL,
        "embed_dims": config.EMBED_DIMS,
        "contracts": [
            {"contract_id": c.contract_id, "fingerprint": c.fingerprint()}
            for c in contracts
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return (matrix / norms).astype(np.float32)


def _normalize_vec(vec: Sequence[float] | np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    return arr / norm if norm else arr


class _dualmethod:
    """Method callable as ``VectorIndex.build(...)`` or ``index.build(...)``.

    Via the class it builds a fresh instance; via an instance it builds
    into that instance.  Either way the built ``VectorIndex`` is returned.
    """

    def __init__(self, func):
        self.func = func
        self.__name__ = func.__name__
        self.__doc__ = func.__doc__

    def __get__(self, obj, objtype=None):
        target = obj if obj is not None else objtype()

        def call(*args, **kwargs):
            return self.func(target, *args, **kwargs)

        return call


class VectorIndex:
    """Per-contract span embedding index for the vector baseline."""

    def __init__(self) -> None:
        self._vectors: dict[int, np.ndarray] = {}
        self._span_ids: dict[int, tuple[str, ...]] = {}
        self.inventory_hash: str | None = None
        self.build_info: dict = {}

    # ------------------------------------------------------------------
    # Build / cache
    # ------------------------------------------------------------------

    @_dualmethod
    def build(self, contracts: Sequence[ContractInput],
              cache_path: str | Path) -> "VectorIndex":
        """Embed every span of ``contracts`` (or load a matching cache).

        The cache at ``cache_path`` (``.npz``) is reused only when its
        stored inventory hash matches these contracts + pinned embedding
        model/dims and its span inventory matches exactly; otherwise all
        spans are re-embedded via ``gemini.embed_texts`` and the cache is
        rewritten atomically.
        """
        contracts = list(contracts)
        cache_path = Path(cache_path)
        expected_hash = inventory_hash(contracts)
        t0 = time.time()

        if cache_path.is_file() and self._try_load_cache(
                cache_path, contracts, expected_hash):
            self.build_info = {
                "cache_hit": True,
                "cache_path": str(cache_path),
                "contracts": len(contracts),
                "spans": sum(len(c.spans) for c in contracts),
                "embedded_spans": 0,
                "inventory_hash": expected_hash,
                "embed_model": config.EMBED_MODEL,
                "build_latency_s": round(time.time() - t0, 3),
            }
            return self

        texts: list[str] = []
        owners: list[int] = []
        span_ids: list[str] = []
        for contract in contracts:
            for span in contract.spans:
                texts.append(span.text)
                owners.append(contract.contract_id)
                span_ids.append(span.span_id)

        vectors = (gemini.embed_texts(texts, task_type="RETRIEVAL_DOCUMENT",
                                      purpose="embed_index")
                   if texts else [])
        matrix = _normalize_rows(np.asarray(vectors, dtype=np.float32)) \
            if vectors else np.zeros((0, config.EMBED_DIMS), dtype=np.float32)

        self._vectors = {}
        self._span_ids = {}
        offset = 0
        for contract in contracts:
            n = len(contract.spans)
            self._vectors[contract.contract_id] = matrix[offset:offset + n]
            self._span_ids[contract.contract_id] = contract.span_ids
            offset += n
        self.inventory_hash = expected_hash

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(cache_path.suffix + ".tmp.npz")
        np.savez_compressed(
            tmp_path,
            vectors=matrix,
            span_ids=np.asarray(span_ids),
            contract_ids=np.asarray(owners, dtype=np.int64),
            inventory_hash=np.asarray(expected_hash),
            embed_model=np.asarray(config.EMBED_MODEL),
        )
        tmp_path.replace(cache_path)

        self.build_info = {
            "cache_hit": False,
            "cache_path": str(cache_path),
            "contracts": len(contracts),
            "spans": len(texts),
            "embedded_spans": len(texts),
            "inventory_hash": expected_hash,
            "embed_model": config.EMBED_MODEL,
            "build_latency_s": round(time.time() - t0, 3),
        }
        return self

    def _try_load_cache(self, cache_path: Path,
                        contracts: Sequence[ContractInput],
                        expected_hash: str) -> bool:
        try:
            with np.load(cache_path, allow_pickle=False) as data:
                if str(data["inventory_hash"]) != expected_hash:
                    return False
                if str(data["embed_model"]) != config.EMBED_MODEL:
                    return False
                matrix = _normalize_rows(np.asarray(data["vectors"], dtype=np.float32))
                span_ids = [str(s) for s in data["span_ids"]]
                owners = [int(c) for c in data["contract_ids"]]
        except Exception:
            return False  # corrupt/foreign cache: rebuild, never trust it

        expected_span_ids = [s.span_id for c in contracts for s in c.spans]
        if span_ids != expected_span_ids or matrix.shape[0] != len(span_ids):
            return False

        self._vectors = {}
        self._span_ids = {}
        offset = 0
        for contract in contracts:
            n = len(contract.spans)
            if owners[offset:offset + n] != [contract.contract_id] * n:
                return False
            self._vectors[contract.contract_id] = matrix[offset:offset + n]
            self._span_ids[contract.contract_id] = contract.span_ids
            offset += n
        self.inventory_hash = expected_hash
        return True

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------

    def retrieve(
        self,
        contract: ContractInput,
        hypothesis_text: str,
        budget_tokens: int = config.CONTEXT_BUDGET_TOKENS,
        query_vec: Sequence[float] | np.ndarray | None = None,
    ) -> tuple[list[SourceSpan], dict]:
        """Top-k cosine retrieval within ``contract``, packed to budget.

        Returns ``(packed_spans, info)`` where ``packed_spans`` are the
        spans actually supplied to the shared answer layer, in rank order.
        Pass ``query_vec`` (from :meth:`embed_hypotheses`) to avoid
        re-embedding the same hypothesis for every contract.
        """
        t0 = time.time()
        if contract.contract_id not in self._vectors:
            raise KeyError(
                f"contract {contract.contract_id} is not in this VectorIndex; "
                "build the index over its split first")
        if self._span_ids[contract.contract_id] != contract.span_ids:
            raise ValueError(
                f"span inventory for contract {contract.contract_id} does not "
                "match the index; rebuild the index")

        if query_vec is None:
            query_vec = gemini.embed_texts(
                [hypothesis_text], task_type="RETRIEVAL_QUERY",
                purpose="embed_query")[0]
        query = _normalize_vec(query_vec)
        matrix = self._vectors[contract.contract_id]
        if matrix.shape[0] and matrix.shape[1] != query.shape[0]:
            raise ValueError(
                f"query dim {query.shape[0]} != index dim {matrix.shape[1]}")

        scores = matrix @ query if matrix.shape[0] else np.zeros(0, dtype=np.float32)
        top_k = min(config.VECTOR_TOP_K, len(contract.spans))
        ranked_idx = np.argsort(-scores, kind="stable")[:top_k]
        ranked = [(contract.spans[int(i)], float(scores[int(i)]))
                  for i in ranked_idx]
        packed = pack_context(ranked, budget_tokens)
        score_by_id = {span.span_id: score for span, score in ranked}

        info = {
            "contract_id": contract.contract_id,
            "retrieved_span_ids": [span.span_id for span in packed],
            "scores": [round(score_by_id[span.span_id], 6) for span in packed],
            "candidate_span_ids": [span.span_id for span, _ in ranked],
            "candidate_scores": [round(score, 6) for _, score in ranked],
            "context_tokens": context_token_count(packed),
            "budget_tokens": budget_tokens,
            "top_k": top_k,
            "retrieval_latency_s": round(time.time() - t0, 6),
        }
        return packed, info

    @staticmethod
    def embed_hypotheses(
        hypotheses: Iterable[Hypothesis | dict | tuple[str, str]],
    ) -> dict[str, list[float]]:
        """Embed the 17 fixed hypotheses once, keyed by hypothesis_id.

        Accepts ``Hypothesis`` objects, dicts with hypothesis_id/text (or
        hypothesis), or ``(hypothesis_id, text)`` tuples.  Feed the vectors
        to :meth:`retrieve` as ``query_vec`` so each hypothesis is embedded
        once per run, not once per contract.
        """
        items: list[tuple[str, str]] = []
        for hyp in hypotheses:
            if isinstance(hyp, Hypothesis):
                items.append((hyp.hypothesis_id, hyp.text))
            elif isinstance(hyp, dict):
                items.append((str(hyp["hypothesis_id"]),
                              str(hyp.get("text", hyp.get("hypothesis", "")))))
            else:
                hyp_id, text = hyp
                items.append((str(hyp_id), str(text)))
        if not items:
            return {}
        vectors = gemini.embed_texts(
            [text for _id, text in items], task_type="RETRIEVAL_QUERY",
            purpose="embed_query")
        return {hyp_id: _normalize_vec(vec).tolist()
                for (hyp_id, _text), vec in zip(items, vectors)}
