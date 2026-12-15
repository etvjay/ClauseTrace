"""Benchmark runner: ingest -> retrieve (cached) -> answer (checkpointed) -> metrics.

Arms: vector | graph | graph_no_traversal (ablation, depth=0).
Gold is read only for metrics/recall reporting, never for retrieval or prompts.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config, graph_arm
from .answer import PROMPT_HASH, answer_question, pack_context
from .data import load_split
from .evaluate import evaluate_predictions
from .gemini import LEDGER
from .vector_arm import VectorIndex

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "artifacts" / "cache"


def _jsonl(path: Path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _append_jsonl(path: Path, row: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


async def ingest_split(split_name: str, limit: int | None = None, concurrency: int = 4):
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    contracts = split.contracts[:limit] if limit else split.contracts
    sem = asyncio.Semaphore(concurrency)

    async def one(c):
        async with sem:
            try:
                info = await graph_arm.ingest(c)
                print(f"ingest {split_name} {c.contract_id}: entities={info['entities']} "
                      f"relations={info['relations']} links={info['supported_by_links']} "
                      f"cost=${info['extraction_cost_usd']:.4f} skipped={info['skipped']}",
                      flush=True)
                return info
            except Exception as e:
                print(f"ingest FAILED {split_name} {c.contract_id}: {e}", flush=True)
                return {"contract_id": c.contract_id, "error": str(e)[:400]}

    results = await asyncio.gather(*[one(c) for c in contracts])
    ok = [r for r in results if "error" not in r]
    summary = {"split": split_name, "contracts": len(contracts), "ok": len(ok),
               "failed": len(results) - len(ok),
               # per-contract ledger deltas overlap under concurrency; split total
               # comes from the purpose ledger instead (accurate, not double-counted)
               "extraction_cost_usd": round(LEDGER.snapshot()["by_purpose"].get(
                   "graph_extraction", {}).get("usd", 0.0), 6),
               "extraction_calls": LEDGER.snapshot()["by_purpose"].get(
                   "graph_extraction", {}).get("calls", 0),
               "avg_entities": round(statistics.mean(r["entities"] for r in ok), 1) if ok else 0,
               "avg_relations": round(statistics.mean(r["relations"] for r in ok), 1) if ok else 0,
               "avg_links": round(statistics.mean(r["supported_by_links"] for r in ok), 1) if ok else 0,
               "ledger": LEDGER.snapshot()}
    (CACHE / f"ingest-{split_name}.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    return summary


async def graph_retrievals(split_name: str, arm: str, limit: int | None = None):
    """Cache ranked span ids + path material per (contract, hypothesis)."""
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    contracts = split.contracts[:limit] if limit else split.contracts
    depth = 0 if arm == "graph_no_traversal" else config.GRAPH_DEPTH
    out = CACHE / f"retrieval-{split_name}-{arm}.jsonl"
    done = {(r["contract_id"], r["hypothesis_id"]) for r in _jsonl(out)}
    sem = asyncio.Semaphore(16)

    async def one(c, h):
        if (c.contract_id, h.hypothesis_id) in done:
            return
        async with sem:
            try:
                ranked, info = await graph_arm.retrieve_ranked(c, h.text, depth=depth)
                row = {"contract_id": c.contract_id, "hypothesis_id": h.hypothesis_id,
                       "ranked_span_ids": [s.span_id for s, _ in ranked],
                       "scores": [round(sc, 3) for _, sc in ranked],
                       "retrieval_latency_s": info["retrieval_latency_s"],
                       "seeds": info["seeds"], "relations": info["relations"],
                       "entity_names": info["entity_names"],
                       "subgraph_entities": info["subgraph_entities"],
                       "candidate_spans": info["candidate_spans"]}
            except Exception as e:
                row = {"contract_id": c.contract_id, "hypothesis_id": h.hypothesis_id,
                       "ranked_span_ids": [], "scores": [], "error": str(e)[:400],
                       "retrieval_latency_s": 0, "seeds": [], "relations": [],
                       "entity_names": {}, "subgraph_entities": 0, "candidate_spans": 0}
            _append_jsonl(out, row)

    await asyncio.gather(*[one(c, h) for c in contracts for h in split.hypotheses])
    print(f"{arm} retrievals cached: {len(_jsonl(out))} -> {out}")


def vector_retrievals(split_name: str, limit: int | None = None):
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    contracts = list(split.contracts[:limit] if limit else split.contracts)
    index = VectorIndex.build(contracts, CACHE / f"embeddings-{split_name}.npz")
    hyp_vecs = VectorIndex.embed_hypotheses(split.hypotheses)
    out = CACHE / f"retrieval-{split_name}-vector.jsonl"
    if out.exists():
        out.unlink()
    for c in contracts:
        for h in split.hypotheses:
            packed, info = index.retrieve(c, h.text, query_vec=hyp_vecs[h.hypothesis_id])
            _append_jsonl(out, {"contract_id": c.contract_id, "hypothesis_id": h.hypothesis_id,
                                "ranked_span_ids": info["retrieved_span_ids"],
                                "packed_span_ids": [s.span_id for s in packed],
                                "scores": info.get("scores", []),
                                "retrieval_latency_s": info["retrieval_latency_s"],
                                "context_tokens": info["context_tokens"]})
    print(f"vector retrievals cached: {len(_jsonl(out))} -> {out}; ledger={LEDGER.snapshot()}")


def answer_arm(split_name: str, arm: str, run_dir: Path, limit: int | None = None,
               concurrency: int = 16):
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    contracts = {c.contract_id: c for c in (split.contracts[:limit] if limit else split.contracts)}
    hyps = {h.hypothesis_id: h for h in split.hypotheses}
    retrievals = {(r["contract_id"], r["hypothesis_id"]): r
                  for r in _jsonl(CACHE / f"retrieval-{split_name}-{arm}.jsonl")}
    out = run_dir / f"predictions.{arm}.jsonl"
    done = {(r["contract_id"], r["hypothesis_id"]) for r in _jsonl(out)}
    tasks = [(cid, hid) for cid in contracts for hid in hyps if (cid, hid) not in done]
    print(f"{arm}: {len(tasks)} answers to run, {len(done)} checkpointed", flush=True)

    def one(cid, hid):
        c, h = contracts[cid], hyps[hid]
        ret = retrievals.get((cid, hid), {"ranked_span_ids": []})
        span_by_id = {s.span_id: s for s in c.spans}
        ranked = [(span_by_id[sid], 1.0) for sid in ret["ranked_span_ids"] if sid in span_by_id]
        packed = pack_context(ranked, config.CONTEXT_BUDGET_TOKENS)
        ctx_tokens = sum(config.count_tokens(f"[{s.span_id}] {s.text}") for s in packed)
        t0 = time.time()
        try:
            ans = answer_question(h.text, packed, purpose=f"answer_{arm}")
            row = {"contract_id": cid, "hypothesis_id": hid, "arm": arm,
                   "label": ans["label"], "rationale": ans["rationale"],
                   "evidence_span_ids": ans["evidence_span_ids"],
                   "retrieved_span_ids": [s.span_id for s in packed],
                   "context_tokens": ctx_tokens,
                   "retrieval_latency_s": ret.get("retrieval_latency_s", 0),
                   "answer_latency_s": ans["usage"]["latency_s"],
                   "input_tokens": ans["usage"]["input_tokens"],
                   "output_tokens": ans["usage"]["output_tokens"],
                   "cost_usd": ans["usage"]["cost_usd"], "error": None}
            if arm.startswith("graph"):
                row["path"] = graph_arm.build_path(ans["evidence_span_ids"], c, ret)
                row["seeds"] = ret.get("seeds", [])
        except Exception as e:
            row = {"contract_id": cid, "hypothesis_id": hid, "arm": arm, "label": None,
                   "rationale": "", "evidence_span_ids": [],
                   "retrieved_span_ids": [s.span_id for s in packed],
                   "context_tokens": ctx_tokens,
                   "retrieval_latency_s": ret.get("retrieval_latency_s", 0),
                   "answer_latency_s": round(time.time() - t0, 3),
                   "input_tokens": 0, "output_tokens": 0, "cost_usd": 0,
                   "error": str(e)[:400]}
        return row

    n = 0
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = [ex.submit(one, cid, hid) for cid, hid in tasks]
        for fut in as_completed(futures):
            _append_jsonl(out, fut.result())
            n += 1
            if n % 200 == 0:
                print(f"{arm}: {n}/{len(tasks)} ledger=${LEDGER.snapshot()['spent_usd']:.3f}",
                      flush=True)
    print(f"{arm} done: {len(_jsonl(out))} predictions -> {out}")


def retrieval_recall(split_name: str, arm: str, limit: int | None = None) -> dict:
    """Gold evidence recall inside packed context (evaluator-side only)."""
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    contracts = {c.contract_id: c for c in (split.contracts[:limit] if limit else split.contracts)}
    retrievals = {(r["contract_id"], r["hypothesis_id"]): r
                  for r in _jsonl(CACHE / f"retrieval-{split_name}-{arm}.jsonl")}
    hits = total = exact = cases = 0
    for g in split.gold:
        if g.contract_id not in contracts or not g.gold_span_ids:
            continue
        c = contracts[g.contract_id]
        span_by_id = {s.span_id: s for s in c.spans}
        ret = retrievals.get((g.contract_id, g.hypothesis_id), {"ranked_span_ids": []})
        ranked = [(span_by_id[sid], 1.0) for sid in ret["ranked_span_ids"] if sid in span_by_id]
        packed = {s.span_id for s in pack_context(ranked, config.CONTEXT_BUDGET_TOKENS)}
        gold = set(g.gold_span_ids)
        hits += len(gold & packed)
        total += len(gold)
        exact += 1 if gold <= packed else 0
        cases += 1
    return {"arm": arm, "evidence_recall_at_budget": round(hits / total, 4) if total else 0,
            "full_evidence_in_context_rate": round(exact / cases, 4) if cases else 0,
            "gold_evidence_spans": total, "cases": cases}


def finalize(split_name: str, arms: list[str], run_dir: Path, limit: int | None = None):
    split = load_split(ROOT / "data" / "contract-nli.zip", split_name)
    gold = [g for g in split.gold if limit is None or
            g.contract_id in {c.contract_id for c in split.contracts[:limit]}]
    report = {"split": split_name, "arms": {}, "ledger": LEDGER.snapshot(),
              "config": config.config_dict(), "config_hash": config.config_hash(),
              "prompt_hash": PROMPT_HASH}
    for arm in arms:
        preds = _jsonl(run_dir / f"predictions.{arm}.jsonl")
        metrics = evaluate_predictions(gold, preds)
        lat = sorted(p["retrieval_latency_s"] + p["answer_latency_s"] for p in preds)
        def pct(p):
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 3) if lat else 0
        report["arms"][arm] = {
            "metrics": metrics, "predictions": len(preds),
            "errors": sum(1 for p in preds if p.get("error")),
            "median_latency_s": round(statistics.median(lat), 3) if lat else 0,
            "p95_latency_s": pct(0.95),
            "answer_cost_usd": round(sum(p["cost_usd"] for p in preds), 6),
            "avg_context_tokens": round(statistics.mean(p["context_tokens"] for p in preds), 1) if preds else 0,
            "retrieval_recall": retrieval_recall(split_name, arm, limit),
        }
    if "graph" in report["arms"] and "vector" in report["arms"]:
        g, v = report["arms"]["graph"]["metrics"], report["arms"]["vector"]["metrics"]
        report["win_check"] = {
            "evidence_f1_delta": round(g["evidence"]["f1"] - v["evidence"]["f1"], 4),
            "macro_f1_delta": round(g["macro_f1"] - v["macro_f1"], 4),
            "pre_registered_win": bool(
                g["evidence"]["f1"] - v["evidence"]["f1"] >= config.WIN_EVIDENCE_F1_DELTA
                and g["macro_f1"] - v["macro_f1"] >= -config.WIN_MACRO_F1_TOLERANCE),
        }
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(json.dumps(report, indent=1, default=str))
    print(json.dumps(report, indent=1, default=str)[:6000])
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["ingest", "retrieve", "answer", "finalize", "recall"])
    ap.add_argument("--split", default="dev")
    ap.add_argument("--arm", default="graph")
    ap.add_argument("--arms", default="vector,graph")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--run", default="dev1")
    args = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    run_dir = ROOT / "artifacts" / "eval" / args.run
    run_dir.mkdir(parents=True, exist_ok=True)
    if args.cmd == "ingest":
        asyncio.run(ingest_split(args.split, args.limit))
    elif args.cmd == "retrieve":
        if args.arm == "vector":
            vector_retrievals(args.split, args.limit)
        else:
            asyncio.run(graph_retrievals(args.split, args.arm, args.limit))
    elif args.cmd == "answer":
        answer_arm(args.split, args.arm, run_dir, args.limit)
    elif args.cmd == "recall":
        print(json.dumps(retrieval_recall(args.split, args.arm, args.limit), indent=1))
    elif args.cmd == "finalize":
        finalize(args.split, args.arms.split(","), run_dir, args.limit)


if __name__ == "__main__":
    main()
