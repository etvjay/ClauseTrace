"""Evaluator for ContractNLI predictions.  Stdlib only, no provider calls.

Prediction dict shape (extra keys are ignored, so run artifacts may carry
latency/cost/path fields alongside):

    {"contract_id": 1, "hypothesis_id": "nda-1",
     "label": "Entailment", "evidence_span_ids": ["1:0", "1:3"],
     "error": null}                      # optional; truthy == failed

Rules (OBJECTIVE.md sections 6-7):
  * A missing, malformed, unknown-label, or errored prediction is a failed
    prediction: counted wrong for accuracy, a false negative for its gold
    class, and never rewritten as ``NotMentioned``.
  * Evidence precision/recall/F1 are micro-averaged over gold
    ``Entailment``/``Contradiction`` cases only.  Gold ``NotMentioned``
    cases are excluded from that calculation, counted separately, and
    checked for empty predicted evidence.
  * Duplicate predictions for one (contract, hypothesis): the first wins,
    extras are counted in ``duplicate_predictions``.
  * Predictions with no matching gold record are counted in
    ``unknown_predictions`` and otherwise ignored.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .data import LABELS, GoldRecord, load_gold

FAILED = "__failed__"


@dataclass(frozen=True)
class Prediction:
    contract_id: int | str
    hypothesis_id: str
    label: str | None = None
    evidence_span_ids: tuple[str, ...] = ()
    error: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (str(self.contract_id), self.hypothesis_id)

    @property
    def failed(self) -> bool:
        return bool(self.error) or self.label not in LABELS


def _as_prediction(raw: Prediction | Mapping[str, Any]) -> Prediction:
    if isinstance(raw, Prediction):
        return raw
    evidence = raw.get("evidence_span_ids") or raw.get("evidence") or []
    if isinstance(evidence, str):
        evidence = [evidence]
    error = raw.get("error")
    return Prediction(
        contract_id=raw.get("contract_id", ""),
        hypothesis_id=str(raw.get("hypothesis_id", "")),
        label=raw.get("label") or raw.get("predicted_label") or raw.get("choice"),
        evidence_span_ids=tuple(str(s) for s in evidence),
        error=str(error) if error else None,
    )


def _as_gold(raw: GoldRecord | Mapping[str, Any]) -> GoldRecord:
    if isinstance(raw, GoldRecord):
        return raw
    return GoldRecord(
        contract_id=int(raw["contract_id"]),
        hypothesis_id=str(raw["hypothesis_id"]),
        hypothesis_text=str(raw.get("hypothesis_text", "")),
        choice=str(raw.get("choice") or raw.get("gold_label") or raw.get("label")),
        gold_span_ids=tuple(str(s) for s in raw.get("gold_span_ids", ())),
        split=str(raw.get("split", "")),
    )


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def evaluate_predictions(
    gold: Iterable[GoldRecord | Mapping[str, Any]],
    predictions: Iterable[Prediction | Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute classification + evidence metrics.  Returns a JSON-able dict."""
    gold_records = [_as_gold(g) for g in gold]
    gold_keys = {g.key for g in gold_records}
    if len(gold_keys) != len(gold_records):
        raise ValueError("duplicate gold records for the same (contract, hypothesis)")

    pred_by_key: dict[tuple[str, str], Prediction] = {}
    duplicate_predictions = 0
    unknown_predictions = 0
    for raw in predictions:
        pred = _as_prediction(raw)
        if pred.key not in gold_keys:
            unknown_predictions += 1
        elif pred.key in pred_by_key:
            duplicate_predictions += 1
        else:
            pred_by_key[pred.key] = pred

    total = len(gold_records)
    correct = 0
    failed = 0
    missing = 0
    confusion: dict[str, Counter[str]] = {label: Counter() for label in LABELS}
    per_hyp_total: Counter[str] = Counter()
    per_hyp_correct: Counter[str] = Counter()

    ev_tp = ev_fp = ev_fn = 0
    ev_cases = 0
    ev_exact = 0
    nm_cases = 0
    nm_empty = 0

    for record in gold_records:
        per_hyp_total[record.hypothesis_id] += 1
        pred = pred_by_key.get(record.key)
        if pred is None:
            missing += 1
            failed += 1
            confusion[record.choice][FAILED] += 1
            pred_label: str | None = None
            pred_evidence: set[str] = set()
        elif pred.failed:
            failed += 1
            confusion[record.choice][FAILED] += 1
            pred_label = None
            pred_evidence = set()  # errored output earns no evidence credit
        else:
            pred_label = pred.label
            confusion[record.choice][str(pred_label)] += 1
            pred_evidence = set(pred.evidence_span_ids)
            if pred_label == record.choice:
                correct += 1
                per_hyp_correct[record.hypothesis_id] += 1

        if record.choice == "NotMentioned":
            nm_cases += 1
            if not pred_evidence:
                nm_empty += 1
        else:
            ev_cases += 1
            gold_evidence = set(record.gold_span_ids)
            ev_tp += len(pred_evidence & gold_evidence)
            ev_fp += len(pred_evidence - gold_evidence)
            ev_fn += len(gold_evidence - pred_evidence)
            if pred_evidence == gold_evidence:
                ev_exact += 1

    per_class: dict[str, Any] = {}
    for label in LABELS:
        tp = confusion[label][label]
        fp = sum(confusion[other][label] for other in LABELS if other != label)
        fn = sum(confusion[label].values()) - tp
        per_class[label] = {
            "support": int(sum(confusion[label].values())),
            "tp": int(tp),
            "fp": int(fp),
            "fn": int(fn),
            **_prf(tp, fp, fn),
        }
    macro_f1 = sum(per_class[label]["f1"] for label in LABELS) / len(LABELS)

    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "macro_f1": macro_f1,
        "per_class": per_class,
        "confusion": {
            gold_label: {pred_label: int(n) for pred_label, n in sorted(row.items())}
            for gold_label, row in confusion.items()
        },
        "failed_predictions": failed,
        "missing_predictions": missing,
        "duplicate_predictions": duplicate_predictions,
        "unknown_predictions": unknown_predictions,
        "evidence": {
            **_prf(ev_tp, ev_fp, ev_fn),
            "tp": ev_tp,
            "fp": ev_fp,
            "fn": ev_fn,
            "positive_cases": ev_cases,
            "exact_match_rate": ev_exact / ev_cases if ev_cases else 0.0,
            "not_mentioned_cases": nm_cases,
            "not_mentioned_predicted_empty": nm_empty,
            "not_mentioned_predicted_nonempty": nm_cases - nm_empty,
            "not_mentioned_empty_rate": nm_empty / nm_cases if nm_cases else 0.0,
        },
        "per_hypothesis": {
            hid: {
                "total": int(per_hyp_total[hid]),
                "correct": int(per_hyp_correct[hid]),
                "accuracy": per_hyp_correct[hid] / per_hyp_total[hid],
            }
            for hid in sorted(per_hyp_total)
        },
    }


# Short alias other lanes may reach for.
evaluate = evaluate_predictions


def load_predictions_jsonl(path: str | Path) -> list[dict[str, Any]]:
    predictions: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: prediction row is not an object")
            predictions.append(row)
    return predictions


def replay(
    gold: Iterable[GoldRecord | Mapping[str, Any]],
    predictions_path: str | Path,
) -> dict[str, Any]:
    """Recompute metrics from saved predictions; contacts no provider."""
    return evaluate_predictions(gold, load_predictions_jsonl(predictions_path))


evaluate_jsonl = replay


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay saved predictions against ContractNLI gold (no provider calls)."
    )
    parser.add_argument("--source", default="data/contract-nli.zip")
    parser.add_argument("--split", default="dev", choices=("train", "dev", "test"))
    parser.add_argument("--predictions", required=True, help="predictions .jsonl path")
    parser.add_argument("--out", default=None, help="optional metrics JSON output path")
    args = parser.parse_args(argv)
    metrics = replay(load_gold(args.source, args.split), args.predictions)
    metrics = {"split": args.split, "predictions": args.predictions, **metrics}
    text = json.dumps(metrics, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
