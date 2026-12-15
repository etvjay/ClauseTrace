"""ClauseTrace: traceable NDA contract reasoning (SelfGraph + HydraDB).

Exports are lazy so ``python -m clausetrace.data`` / ``clausetrace.evaluate``
run without import warnings and ingestion code can import ``clausetrace.data``
without pulling in the evaluator.
"""

from typing import Any

_EXPORTS = {
    "CANONICAL_URL": "data",
    "LABELS": "data",
    "SPLITS": "data",
    "ContractInput": "data",
    "GoldRecord": "data",
    "Hypothesis": "data",
    "SourceSpan": "data",
    "SplitData": "data",
    "assert_no_gold": "data",
    "build_manifest": "data",
    "ingestion_fingerprint": "data",
    "ingestion_view": "data",
    "load_contracts": "data",
    "load_gold": "data",
    "load_hypotheses": "data",
    "load_split": "data",
    "validate_offsets": "data",
    "Prediction": "evaluate",
    "evaluate_predictions": "evaluate",
    "load_predictions_jsonl": "evaluate",
    "replay": "evaluate",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        from importlib import import_module

        return getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
