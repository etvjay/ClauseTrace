#!/usr/bin/env python3
"""Build demo/demo_data.json from real evaluation artifacts.

Reads predictions.{graph,vector}.jsonl + metrics.json from
artifacts/eval/<run>/ and contract text/spans from data/contract-nli.zip
(via clausetrace.data, ingestion view only). Gold labels/evidence are
never read into the output. If predictions are missing, exits with a
clear message and writes nothing.

Schema: see demo/README.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clausetrace import config  # noqa: E402
from clausetrace.data import load_split  # noqa: E402

LABELS = {"Entailment", "Contradiction", "NotMentioned"}


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _node_name(node_id: str, name: str | None) -> str:
    """Render a graph node for the demo: source spans as 'contract:idx'
    (styled as span nodes by the page), other entities by display name."""
    if node_id.startswith("sourcespan:"):
        tail = node_id.split(":", 1)[1]          # e.g. "123-41"
        contract, _, idx = tail.rpartition("-")
        if contract and idx.isdigit():
            return f"{contract}:{idx}"
    return name or node_id


def _path(row: dict) -> list[dict]:
    edges = []
    for edge in row.get("path") or []:
        if not isinstance(edge, dict) or "type" not in edge:
            continue
        edges.append({
            "from": _node_name(str(edge.get("from", "")), edge.get("from_name")),
            "type": str(edge["type"]),
            "to": _node_name(str(edge.get("to", "")), edge.get("to_name")),
        })
    return edges


def _arm_metrics(metrics: dict | None, arm: str, split: str) -> dict | None:
    if not metrics:
        return None
    arm_data = (metrics.get("arms") or {}).get(arm)
    if not arm_data:
        return None
    m = arm_data.get("metrics") or {}
    evidence = m.get("evidence") or {}
    if "accuracy" not in m or "macro_f1" not in m:
        return None
    out = {
        "accuracy": m["accuracy"],
        "macro_f1": m["macro_f1"],
        "evidence_precision": evidence.get("precision"),
        "evidence_recall": evidence.get("recall"),
        "evidence_f1": evidence.get("f1"),
        "latency_median_ms": round(arm_data.get("median_latency_s", 0) * 1000, 1),
        "latency_p95_ms": round(arm_data.get("p95_latency_s", 0) * 1000, 1),
    }
    predictions = arm_data.get("predictions") or 0
    if predictions and arm_data.get("answer_cost_usd") is not None:
        out["cost_per_question_usd"] = round(
            arm_data["answer_cost_usd"] / predictions, 6)
    # Index-build cost only when actually recorded; never placeholder 0.
    index_cost = None
    ledger = (metrics.get("ledger") or {}).get("by_purpose") or {}
    if arm == "graph":
        ingest = ROOT / "artifacts" / "cache" / f"ingest-{split}.json"
        if ingest.exists():
            index_cost = json.loads(ingest.read_text()).get("extraction_cost_usd")
        if index_cost is None:
            index_cost = (ledger.get("graph_extraction") or {}).get("usd")
    elif arm == "vector":
        index_cost = (ledger.get("embed_index") or {}).get("usd")
    if index_cost is not None:
        out["index_cost_usd"] = index_cost
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", default="test", choices=("train", "dev", "test"))
    ap.add_argument("--run", default="test1")
    ap.add_argument("--max-contracts", type=int, default=6)
    ap.add_argument("--out", default=str(ROOT / "demo" / "demo_data.json"))
    args = ap.parse_args(argv)

    run_dir = ROOT / "artifacts" / "eval" / args.run
    pred_paths = {arm: run_dir / f"predictions.{arm}.jsonl"
                  for arm in ("graph", "vector")}
    missing = [str(p) for p in pred_paths.values()
               if not p.exists() or not p.read_text(encoding="utf-8").strip()]
    if missing:
        print("make_demo_data: no demo data written — predictions missing:\n  "
              + "\n  ".join(missing)
              + f"\nRun the evaluation first (make eval-dev / make eval), "
                f"or pass --run/--split for a completed run.",
              file=sys.stderr)
        return 1

    predictions = {arm: _jsonl(path) for arm, path in pred_paths.items()}
    split = load_split(ROOT / "data" / "contract-nli.zip", args.split)
    contracts = {str(c.contract_id): c for c in split.contracts}

    # Pick contracts with real graph-path examples first: multi-span
    # evidence with a non-empty typed path, then any path, then evidence.
    score: dict[str, tuple[int, int, int]] = {}
    for row in predictions["graph"]:
        cid = str(row.get("contract_id"))
        if cid not in contracts or row.get("error"):
            continue
        path_len = len(row.get("path") or [])
        evidence_len = len(row.get("evidence_span_ids") or [])
        multi = 1 if (path_len and evidence_len >= 2) else 0
        prev = score.get(cid, (0, 0, 0))
        score[cid] = (prev[0] + multi, prev[1] + (1 if path_len else 0),
                      prev[2] + evidence_len)
    ranked = sorted(score, key=lambda cid: score[cid], reverse=True)
    # Fill remaining slots with contracts that have any predictions.
    if len(ranked) < args.max_contracts:
        seen = set(ranked)
        for arm in ("graph", "vector"):
            for row in predictions[arm]:
                cid = str(row.get("contract_id"))
                if cid in contracts and cid not in seen:
                    ranked.append(cid)
                    seen.add(cid)
                if len(ranked) >= args.max_contracts:
                    break
    picked = ranked[:args.max_contracts]
    if not picked:
        print("make_demo_data: predictions exist but none match contracts "
              f"in split '{args.split}'; nothing written.", file=sys.stderr)
        return 1

    results = []
    for arm in ("graph", "vector"):
        for row in predictions[arm]:
            cid = str(row.get("contract_id"))
            if cid not in picked:
                continue
            valid_spans = set(contracts[cid].span_ids)
            label = row.get("label") if row.get("label") in LABELS else None
            results.append({
                "contract_id": cid,
                "hypothesis_id": row.get("hypothesis_id"),
                # Invalid/missing label renders as Needs human review in
                # the demo; never disguised as NotMentioned.
                "arm": arm,
                "label": label,
                "rationale": row.get("rationale") or "",
                "evidence_span_ids": [sid for sid in
                                      (row.get("evidence_span_ids") or [])
                                      if sid in valid_spans],
                "path": _path(row) if arm == "graph" else [],
            })

    metrics_path = run_dir / "metrics.json"
    metrics = (json.loads(metrics_path.read_text(encoding="utf-8"))
               if metrics_path.exists() else None)
    demo_metrics = None
    if metrics:
        graph_m = _arm_metrics(metrics, "graph", args.split)
        vector_m = _arm_metrics(metrics, "vector", args.split)
        if graph_m and vector_m:
            demo_metrics = {"vector": vector_m, "graph": graph_m}

    manifest_path = ROOT / "data" / "manifest.json"
    dataset_sha = None
    if manifest_path.exists():
        dataset_sha = json.loads(
            manifest_path.read_text(encoding="utf-8")).get("archive_sha256")
    run_meta = {
        "run_id": args.run,
        "model": ((metrics or {}).get("config") or {}).get(
            "ANSWER_MODEL", config.ANSWER_MODEL),
        "dataset_sha256": dataset_sha,
        "config_hash": (metrics or {}).get("config_hash") or config.config_hash(),
    }

    demo = {
        "contracts": [{
            "contract_id": cid,
            "file_name": contracts[cid].file_name,
            "text": contracts[cid].text,
            "spans": [{"span_id": s.span_id, "index": s.index,
                       "start": s.start, "end": s.end, "text": s.text}
                      for s in contracts[cid].spans],
        } for cid in picked],
        "hypotheses": [{"hypothesis_id": h.hypothesis_id, "text": h.text}
                       for h in split.hypotheses],
        "results": results,
        "metrics": demo_metrics,
        "run": run_meta,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(demo, indent=1), encoding="utf-8")
    path_examples = sum(1 for r in results if r["arm"] == "graph" and r["path"])
    print(f"wrote {out}: {len(picked)} contracts, {len(results)} results, "
          f"{path_examples} graph results with paths, "
          f"metrics={'present' if demo_metrics else 'null (pending)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
