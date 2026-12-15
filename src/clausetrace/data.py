"""Leakage-safe ContractNLI loading.

The central design rule in this module is structural, not conventional:
``ContractInput`` (the only object ingestion/retrieval/prompt code should
receive) has no field capable of holding a gold label or gold evidence
selection.  Gold annotations are parsed into the separate ``GoldRecord``
type, which only evaluator code should import/use.

Stdlib only.  A ``source`` may be:
  * the canonical ``contract-nli.zip`` archive,
  * an extracted directory (either the archive root, ``contract-nli/``,
    or a directory directly containing ``train.json`` etc.), or
  * a single split JSON file (only that split is then available).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

CANONICAL_URL = "https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip"
DATASET_PAGE = "https://stanfordnlp.github.io/contract-nli/"
PAPER_URL = "https://aclanthology.org/2021.findings-emnlp.164/"
LICENSE_NOTICE = (
    "ContractNLI is released under CC BY 4.0 subject to the dataset terms; "
    "cite Koreeda and Manning, Findings of EMNLP 2021."
)
SPLITS = ("train", "dev", "test")
LABELS = ("Entailment", "Contradiction", "NotMentioned")

# Keys that must never appear in anything handed to ingestion / retrieval /
# prompt construction.  ``spans`` is deliberately *not* forbidden: the
# candidate span inventory is a permitted non-label input.  What is
# forbidden is the annotation object that selects gold spans.
FORBIDDEN_INGESTION_KEYS = frozenset(
    {
        "annotation_sets",
        "annotations",
        "choice",
        "gold",
        "gold_choice",
        "gold_label",
        "gold_span_ids",
        "gold_spans",
        "label",
    }
)


def _natural_key(value: str) -> tuple[Any, ...]:
    """Sort ``nda-2`` before ``nda-10``."""
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", value))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Hypothesis:
    hypothesis_id: str
    short_description: str
    text: str

    @property
    def hypothesis(self) -> str:  # dataset field name, for convenience
        return self.text


@dataclass(frozen=True)
class SourceSpan:
    """One candidate source unit from the benchmark span inventory."""

    span_id: str  # f"{contract_id}:{index}"
    index: int
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class ContractInput:
    """Everything a system under test may see about one contract.

    There is intentionally no label/annotation/gold field.  Do not add one:
    tests assert the exact field set.
    """

    contract_id: int
    file_name: str
    text: str
    spans: tuple[SourceSpan, ...]
    text_sha256: str
    split: str = ""

    @property
    def span_ids(self) -> tuple[str, ...]:
        return tuple(span.span_id for span in self.spans)

    def span_by_id(self, span_id: str) -> SourceSpan:
        for span in self.spans:
            if span.span_id == span_id:
                return span
        raise KeyError(f"unknown span_id for contract {self.contract_id}: {span_id}")

    def ingestion_view(self) -> dict[str, Any]:
        """Plain-dict view safe to hand to indexing/retrieval/prompt code."""
        return ingestion_view(self)

    def fingerprint(self) -> str:
        """Hash proving two systems received identical text + span inventory."""
        return ingestion_fingerprint(self)


@dataclass(frozen=True)
class GoldRecord:
    """Evaluator-only gold annotation.  Never pass to ingestion code."""

    contract_id: int
    hypothesis_id: str
    hypothesis_text: str
    choice: str
    gold_span_ids: tuple[str, ...] = ()
    split: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (str(self.contract_id), self.hypothesis_id)


@dataclass(frozen=True)
class SplitData:
    split: str
    contracts: tuple[ContractInput, ...]
    gold: tuple[GoldRecord, ...]
    hypotheses: tuple[Hypothesis, ...]

    def contract_by_id(self, contract_id: int | str) -> ContractInput:
        for contract in self.contracts:
            if str(contract.contract_id) == str(contract_id):
                return contract
        raise KeyError(f"contract {contract_id} not in split {self.split}")


# --------------------------------------------------------------------------
# Leakage guard
# --------------------------------------------------------------------------


def assert_no_gold(obj: Any, _path: str = "$") -> None:
    """Raise ``ValueError`` if a gold-bearing key appears anywhere in ``obj``.

    Accepts dataclasses (via their fields), mappings, and sequences.  This
    is a belt-and-braces check on top of the structural ``ContractInput``
    guarantee, meant for dicts assembled by ingestion/retrieval code.
    """
    if isinstance(obj, ContractInput):
        obj = ingestion_view(obj)
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key) in FORBIDDEN_INGESTION_KEYS:
                raise ValueError(f"gold field {key!r} leaked into ingestion view at {_path}")
            assert_no_gold(value, f"{_path}.{key}")
    elif isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            assert_no_gold(value, f"{_path}[{i}]")
    elif hasattr(obj, "__dataclass_fields__"):
        for name in obj.__dataclass_fields__:  # type: ignore[attr-defined]
            if name in FORBIDDEN_INGESTION_KEYS:
                raise ValueError(f"gold field {name!r} on {type(obj).__name__}")
            assert_no_gold(getattr(obj, name), f"{_path}.{name}")


def ingestion_view(contract: ContractInput) -> dict[str, Any]:
    """The provably gold-free dict view of a contract.

    Keys are an explicit allow-list; the result is checked with
    :func:`assert_no_gold` before returning.
    """
    view: dict[str, Any] = {
        "contract_id": contract.contract_id,
        "file_name": contract.file_name,
        "split": contract.split,
        "text": contract.text,
        "text_sha256": contract.text_sha256,
        "spans": [
            {
                "span_id": span.span_id,
                "index": span.index,
                "start": span.start,
                "end": span.end,
                "text": span.text,
            }
            for span in contract.spans
        ],
    }
    assert_no_gold(view)
    return view


def ingestion_fingerprint(contract: ContractInput) -> str:
    """SHA-256 over canonical JSON of text hash + span inventory.

    Graph and vector arms can record this per contract to prove (GOAL G2)
    they received byte-identical source text and identical candidate spans.
    """
    payload = {
        "contract_id": contract.contract_id,
        "text_sha256": contract.text_sha256,
        "spans": [[s.span_id, s.start, s.end] for s in contract.spans],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return sha256_text(canonical)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def validate_offsets(contract: ContractInput) -> list[str]:
    """Return offset/provenance errors for one contract (empty == valid)."""
    errors: list[str] = []
    text_len = len(contract.text)
    if contract.text_sha256 != sha256_text(contract.text):
        errors.append(f"contract {contract.contract_id}: text_sha256 mismatch")
    seen_ids: set[str] = set()
    for position, span in enumerate(contract.spans):
        where = f"contract {contract.contract_id} span {span.span_id}"
        if span.index != position:
            errors.append(f"{where}: index {span.index} != position {position}")
        if span.span_id != f"{contract.contract_id}:{span.index}":
            errors.append(f"{where}: span_id does not match contract_id:index")
        if span.span_id in seen_ids:
            errors.append(f"{where}: duplicate span_id")
        seen_ids.add(span.span_id)
        if not (0 <= span.start < span.end <= text_len):
            errors.append(
                f"{where}: offsets [{span.start}, {span.end}) outside text length {text_len}"
            )
        elif contract.text[span.start : span.end] != span.text:
            errors.append(f"{where}: text[start:end] != span text")
    return errors


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def _check_split(split: str) -> str:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; expected one of {SPLITS}")
    return split


def _read_split_json(source: str | Path, split: str) -> tuple[dict[str, Any], str]:
    """Return (parsed JSON, archive-relative file name) for one split."""
    _check_split(split)
    path = Path(source)
    if path.is_file() and path.suffix == ".json":
        if path.stem != split:
            raise ValueError(f"{path} is the {path.stem!r} split, not {split!r}")
        return json.loads(path.read_text(encoding="utf-8")), path.name
    if path.is_file():  # zip archive
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            candidates = [
                n for n in names if n == f"{split}.json" or n.endswith(f"/{split}.json")
            ]
            if not candidates:
                raise FileNotFoundError(f"{split}.json not found in archive {path}")
            # Prefer the canonical contract-nli/<split>.json member.
            name = next(
                (n for n in candidates if n == f"contract-nli/{split}.json"),
                sorted(candidates, key=len)[0],
            )
            return json.loads(archive.read(name).decode("utf-8")), name
    if path.is_dir():
        for candidate in (
            path / f"{split}.json",
            path / "contract-nli" / f"{split}.json",
        ):
            if candidate.is_file():
                return (
                    json.loads(candidate.read_text(encoding="utf-8")),
                    str(candidate.relative_to(path)),
                )
        raise FileNotFoundError(f"{split}.json not found under directory {path}")
    raise FileNotFoundError(f"dataset source not found: {path}")


def _parse_hypotheses(raw_labels: Mapping[str, Any]) -> tuple[Hypothesis, ...]:
    hypotheses = [
        Hypothesis(
            hypothesis_id=str(hid),
            short_description=str(meta.get("short_description", "")),
            text=str(meta["hypothesis"]),
        )
        for hid, meta in raw_labels.items()
    ]
    return tuple(sorted(hypotheses, key=lambda h: _natural_key(h.hypothesis_id)))


def _parse_split(raw: Mapping[str, Any], split: str) -> SplitData:
    hypotheses = _parse_hypotheses(raw["labels"])
    hyp_text = {h.hypothesis_id: h.text for h in hypotheses}
    contracts: list[ContractInput] = []
    gold: list[GoldRecord] = []
    seen_ids: set[int] = set()

    for doc in raw["documents"]:
        contract_id = int(doc["id"])
        if contract_id in seen_ids:
            raise ValueError(f"duplicate contract id {contract_id} in split {split}")
        seen_ids.add(contract_id)
        text = str(doc["text"])
        spans = tuple(
            SourceSpan(
                span_id=f"{contract_id}:{index}",
                index=index,
                start=int(start),
                end=int(end),
                text=text[int(start) : int(end)],
            )
            for index, (start, end) in enumerate(doc["spans"])
        )
        contract = ContractInput(
            contract_id=contract_id,
            file_name=str(doc.get("file_name", "")),
            text=text,
            spans=spans,
            text_sha256=sha256_text(text),
            split=split,
        )
        errors = validate_offsets(contract)
        if errors:
            raise ValueError("; ".join(errors[:5]))
        contracts.append(contract)

        # Gold is parsed only into GoldRecord, never onto ContractInput.
        annotation_sets = doc.get("annotation_sets") or []
        annotations = annotation_sets[0].get("annotations", {}) if annotation_sets else {}
        for hypothesis_id in sorted(annotations, key=_natural_key):
            ann = annotations[hypothesis_id]
            choice = str(ann["choice"])
            if choice not in LABELS:
                raise ValueError(
                    f"contract {contract_id} {hypothesis_id}: invalid choice {choice!r}"
                )
            gold_indices = [int(i) for i in ann.get("spans", [])]
            for i in gold_indices:
                if not (0 <= i < len(spans)):
                    raise ValueError(
                        f"contract {contract_id} {hypothesis_id}: "
                        f"gold span index {i} out of range ({len(spans)} spans)"
                    )
            gold.append(
                GoldRecord(
                    contract_id=contract_id,
                    hypothesis_id=str(hypothesis_id),
                    hypothesis_text=hyp_text.get(str(hypothesis_id), ""),
                    choice=choice,
                    gold_span_ids=tuple(f"{contract_id}:{i}" for i in gold_indices),
                    split=split,
                )
            )
    return SplitData(
        split=split,
        contracts=tuple(contracts),
        gold=tuple(gold),
        hypotheses=hypotheses,
    )


def load_split(source: str | Path, split: str) -> SplitData:
    """Load one official split, keeping contracts and gold structurally apart."""
    raw, _name = _read_split_json(source, split)
    return _parse_split(raw, split)


def load_contracts(source: str | Path, split: str) -> tuple[ContractInput, ...]:
    """Ingestion-safe contracts only (no gold objects are returned)."""
    return load_split(source, split).contracts


def load_gold(source: str | Path, split: str) -> tuple[GoldRecord, ...]:
    """Evaluator-only gold records for one split."""
    return load_split(source, split).gold


def load_hypotheses(source: str | Path, split: str = "train") -> tuple[Hypothesis, ...]:
    raw, _name = _read_split_json(source, split)
    return _parse_hypotheses(raw["labels"])


# --------------------------------------------------------------------------
# Manifest / audit
# --------------------------------------------------------------------------


def build_manifest(source: str | Path) -> dict[str, Any]:
    """Machine-readable dataset manifest generated from the archive itself."""
    path = Path(source)
    manifest: dict[str, Any] = {
        "dataset": "ContractNLI",
        "canonical_source_url": CANONICAL_URL,
        "dataset_page": DATASET_PAGE,
        "paper_url": PAPER_URL,
        "license": LICENSE_NOTICE,
        "source_path": str(path),
        "archive_sha256": sha256_file(path) if path.is_file() and path.suffix == ".zip" else None,
        "archive_bytes": path.stat().st_size if path.is_file() else None,
        "splits": {},
        "validation_errors": [],
        "duplicate_contract_ids": [],
    }
    all_ids: dict[int, list[str]] = {}
    hypotheses_seen: tuple[Hypothesis, ...] | None = None

    for split in SPLITS:
        try:
            raw, file_name = _read_split_json(path, split)
        except (FileNotFoundError, ValueError) as exc:
            manifest["validation_errors"].append(f"{split}: {exc}")
            continue
        data = _parse_split(raw, split)
        if hypotheses_seen is None:
            hypotheses_seen = data.hypotheses
        elif data.hypotheses != hypotheses_seen:
            manifest["validation_errors"].append(
                f"{split}: hypothesis set differs from earlier splits"
            )
        label_counts = Counter(g.choice for g in data.gold)
        span_counts = [len(c.spans) for c in data.contracts]
        char_counts = [len(c.text) for c in data.contracts]
        for contract in data.contracts:
            all_ids.setdefault(contract.contract_id, []).append(split)
            manifest["validation_errors"].extend(validate_offsets(contract))
        manifest["splits"][split] = {
            "file_name": file_name,
            "documents": len(data.contracts),
            "hypotheses": len(data.hypotheses),
            "labelled_examples": len(data.gold),
            "label_distribution": {label: int(label_counts.get(label, 0)) for label in LABELS},
            "spans_per_document": {
                "min": min(span_counts) if span_counts else 0,
                "max": max(span_counts) if span_counts else 0,
                "mean": round(sum(span_counts) / len(span_counts), 2) if span_counts else 0.0,
                "total": sum(span_counts),
            },
            "characters_per_document": {
                "min": min(char_counts) if char_counts else 0,
                "max": max(char_counts) if char_counts else 0,
                "mean": round(sum(char_counts) / len(char_counts), 1) if char_counts else 0.0,
            },
            "ingestion_fingerprints_sha256": sha256_text(
                "\n".join(c.fingerprint() for c in data.contracts)
            ),
        }

    manifest["duplicate_contract_ids"] = sorted(
        cid for cid, splits in all_ids.items() if len(splits) > 1
    )
    if manifest["duplicate_contract_ids"]:
        manifest["validation_errors"].append(
            f"contract ids in multiple splits: {manifest['duplicate_contract_ids']}"
        )
    manifest["hypothesis_count"] = len(hypotheses_seen or ())
    manifest["hypothesis_ids"] = [h.hypothesis_id for h in (hypotheses_seen or ())]
    manifest["hypotheses"] = [asdict(h) for h in (hypotheses_seen or ())]
    manifest["total_documents"] = sum(s["documents"] for s in manifest["splits"].values())
    manifest["total_labelled_examples"] = sum(
        s["labelled_examples"] for s in manifest["splits"].values()
    )
    return manifest


def render_dataset_audit(manifest: Mapping[str, Any]) -> str:
    """Human-readable audit (artifacts/verification/02_dataset_audit.md)."""
    lines = [
        "# 02 — ContractNLI dataset audit",
        "",
        "Generated from the canonical archive by `clausetrace.data.build_manifest`; "
        "counts below are computed, not hard-coded.",
        "",
        f"- Canonical source: <{manifest['canonical_source_url']}>",
        f"- Dataset page: <{manifest['dataset_page']}>",
        f"- Paper: <{manifest['paper_url']}>",
        f"- Archive SHA-256: `{manifest.get('archive_sha256')}`",
        f"- Archive bytes: {manifest.get('archive_bytes')}",
        f"- License/attribution: {manifest['license']}",
        f"- Hypotheses: {manifest['hypothesis_count']} "
        f"({', '.join(manifest['hypothesis_ids'])})",
        f"- Total documents: {manifest['total_documents']}",
        f"- Total labelled examples: {manifest['total_labelled_examples']}",
        "",
        "| Split | File | Documents | Examples | Entailment | Contradiction | "
        "NotMentioned | Spans/doc mean (max) | Chars/doc mean |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for split in SPLITS:
        info = manifest["splits"].get(split)
        if not info:
            lines.append(f"| {split} | MISSING | 0 | 0 | 0 | 0 | 0 | - | - |")
            continue
        dist = info["label_distribution"]
        lines.append(
            f"| {split} | `{info['file_name']}` | {info['documents']} | "
            f"{info['labelled_examples']} | {dist['Entailment']} | "
            f"{dist['Contradiction']} | {dist['NotMentioned']} | "
            f"{info['spans_per_document']['mean']} ({info['spans_per_document']['max']}) | "
            f"{info['characters_per_document']['mean']} |"
        )
    lines += [
        "",
        "## Leakage boundary",
        "",
        "- `ContractInput` carries only contract_id, file_name, text, candidate "
        "span inventory (span_id/start/end/text), text_sha256, split. It has no "
        "label/annotation/gold field; `tests/test_data_eval.py` asserts the field set.",
        "- Gold `choice` and gold evidence span IDs exist only on `GoldRecord`, "
        "which only evaluator code should consume.",
        "- `ingestion_view()` is an explicit allow-list dict checked by "
        "`assert_no_gold()`; candidate `spans` are permitted, annotation objects are not.",
        "- Span IDs are `f\"{contract_id}:{index}\"`; offsets are validated so "
        "`text[start:end] == span.text` for every span in every split.",
        "- Per-split `ingestion_fingerprints_sha256` in `data/manifest.json` lets "
        "both arms prove identical text + span inventory per contract.",
        "",
        "## Validation",
        "",
        f"- Duplicate contract IDs across splits: {manifest['duplicate_contract_ids'] or 'none'}",
        f"- Validation errors: {manifest['validation_errors'] or 'none'}",
        "",
        "## Hypotheses",
        "",
    ]
    for hyp in manifest.get("hypotheses", []):
        lines.append(f"- `{hyp['hypothesis_id']}` ({hyp['short_description']}): {hyp['text']}")
    lines.append("")
    return "\n".join(lines)


def write_manifest(source: str | Path, manifest_path: str | Path) -> dict[str, Any]:
    manifest = build_manifest(source)
    out = Path(manifest_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit the ContractNLI archive.")
    parser.add_argument("--source", default="data/contract-nli.zip")
    parser.add_argument("--manifest", default="data/manifest.json")
    parser.add_argument("--audit", default="artifacts/verification/02_dataset_audit.md")
    args = parser.parse_args(argv)
    manifest = write_manifest(args.source, args.manifest)
    audit_path = Path(args.audit)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(render_dataset_audit(manifest), encoding="utf-8")
    print(
        json.dumps(
            {
                "archive_sha256": manifest["archive_sha256"],
                "total_documents": manifest["total_documents"],
                "splits": {
                    s: {
                        "documents": info["documents"],
                        "labelled_examples": info["labelled_examples"],
                    }
                    for s, info in manifest["splits"].items()
                },
                "validation_errors": manifest["validation_errors"],
            },
            indent=2,
        )
    )
    return 1 if manifest["validation_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
