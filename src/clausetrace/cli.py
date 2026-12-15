"""ClauseTrace product CLI.

Ask one question about one contract and inspect the verdict, the exact
evidence quotes, and (graph arm) the typed relationship path:

    python -m clausetrace.cli list --split dev
    python -m clausetrace.cli ask --split dev --contract 3 --hypothesis nda-19
    python -m clausetrace.cli ask --split dev --contract 3 --hypothesis nda-19 --arm vector
    python -m clausetrace.cli ask --split dev --contract 3 --hypothesis nda-19 --json

Graph arm: SelfGraph search seeds + typed traversal over the contract graph
persisted in HydraDB (contract must already be ingested; see run_eval ingest).
Vector arm: ranked spans from the cached vector retrieval for the split
(artifacts/cache/retrieval-<split>-vector.jsonl), same budget, same answer
model and prompt. Any retrieval/provenance/model failure prints an explicit
"Needs human review" state; it is never disguised as NotMentioned.

Decision support, not legal advice.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "contract-nli.zip"
CACHE = ROOT / "artifacts" / "cache"


def _load(split: str, data: Path):
    from .data import load_split

    if not data.exists():
        raise SystemExit(f"dataset archive not found: {data} (use --data)")
    return load_split(data, split)


def cmd_list(args: argparse.Namespace) -> int:
    split = _load(args.split, Path(args.data))
    print(f"split={args.split} contracts={len(split.contracts)} "
          f"hypotheses={len(split.hypotheses)}")
    print("\ncontracts (id  spans  file):")
    for c in split.contracts[: args.limit]:
        print(f"  {c.contract_id:<6} {len(c.spans):<5} {c.file_name}")
    if len(split.contracts) > args.limit:
        print(f"  ... and {len(split.contracts) - args.limit} more (--limit to show)")
    print("\nhypotheses (id  text):")
    for h in split.hypotheses:
        print(f"  {h.hypothesis_id:<8} {h.text}")
    return 0


def _vector_ranked(contract, hypothesis_id: str, split: str):
    """Ranked spans from the cached vector retrieval (no new embedding calls)."""
    cache = CACHE / f"retrieval-{split}-vector.jsonl"
    if not cache.exists():
        raise RuntimeError(
            f"vector retrieval cache missing: {cache} "
            f"(run: python -m clausetrace.run_eval retrieve --split {split} --arm vector)")
    for line in cache.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["contract_id"] == contract.contract_id and \
                row["hypothesis_id"] == hypothesis_id:
            by_id = {s.span_id: s for s in contract.spans}
            ranked = [(by_id[sid], 1.0) for sid in row["ranked_span_ids"]
                      if sid in by_id]
            return ranked, {"retrieval_latency_s": row.get("retrieval_latency_s"),
                            "source": str(cache)}
    raise RuntimeError(
        f"no cached vector retrieval for contract {contract.contract_id} / "
        f"{hypothesis_id} in {cache}")


def cmd_ask(args: argparse.Namespace) -> int:
    from . import config
    from .answer import answer_question, pack_context

    split = _load(args.split, Path(args.data))
    try:
        contract = split.contract_by_id(args.contract)
    except (KeyError, ValueError):
        print(f"Needs human review: contract {args.contract!r} not in split "
              f"{args.split!r}. Try: python -m clausetrace.cli list --split {args.split}")
        return 2
    hyp = next((h for h in split.hypotheses
                if h.hypothesis_id == args.hypothesis), None)
    if hyp is None:
        known = ", ".join(h.hypothesis_id for h in split.hypotheses)
        print(f"Needs human review: unknown hypothesis {args.hypothesis!r}. "
              f"Known: {known}")
        return 2

    try:
        if args.arm == "graph":
            from . import graph_arm

            ranked, info = asyncio.run(
                graph_arm.retrieve_ranked(contract, hyp.text))
        else:
            ranked, info = _vector_ranked(contract, hyp.hypothesis_id, args.split)
        packed = pack_context(ranked, config.CONTEXT_BUDGET_TOKENS)
        if not packed:
            raise RuntimeError("retrieval returned no candidate spans")
        result = answer_question(hyp.text, packed, purpose=f"cli_{args.arm}")
    except Exception as exc:  # retrieval / provenance / model failure
        print("Needs human review")
        print(f"  reason: {exc}")
        print("  A technical failure is reported as needing review, "
              "never as NotMentioned.")
        return 1

    path = []
    if args.arm == "graph":
        from . import graph_arm

        path = graph_arm.build_path(result["evidence_span_ids"], contract, info)

    if args.json:
        print(json.dumps({
            "contract_id": contract.contract_id,
            "file_name": contract.file_name,
            "hypothesis_id": hyp.hypothesis_id,
            "hypothesis": hyp.text,
            "arm": args.arm,
            "label": result["label"],
            "rationale": result["rationale"],
            "evidence": [
                {"span_id": s.span_id, "start": s.start, "end": s.end,
                 "quote": s.text}
                for s in (contract.span_by_id(sid)
                          for sid in result["evidence_span_ids"])],
            "path": path,
            "retrieval": {k: info.get(k) for k in
                          ("retrieval_latency_s", "candidate_spans",
                           "subgraph_entities", "subgraph_relations", "seeds")
                          if k in info},
            "usage": result.get("usage"),
            "limitations": result.get("limitations", []),
        }, indent=2))
        return 0

    print(f"Contract {contract.contract_id} ({contract.file_name}) · "
          f"{hyp.hypothesis_id} · arm={args.arm}")
    print(f"Hypothesis: {hyp.text}\n")
    print(f"Verdict: {result['label']}")
    print(f"Rationale: {result['rationale']}\n")
    if result["evidence_span_ids"]:
        print("Evidence (exact source quotes):")
        for sid in result["evidence_span_ids"]:
            s = contract.span_by_id(sid)
            print(f"  [{s.span_id}] chars {s.start}-{s.end}")
            print(f"    \"{s.text.strip()}\"")
    else:
        print("Evidence: none cited"
              + (" (contract does not mention this hypothesis)"
                 if result["label"] == "NotMentioned" else ""))
    if args.arm == "graph":
        print("\nGraph path (typed relations from HydraDB):")
        if path:
            for e in path:
                print(f"  {e.get('from_name', e['from'])} "
                      f"--{e['type']}--> {e.get('to_name', e['to'])}")
        else:
            print("  (no typed path recorded for the cited evidence)")
    else:
        print("\nVector baseline: passages ranked by similarity; "
              "there is no relationship path.")
    for note in result.get("limitations", []):
        print(f"Note: {note}")
    print("\nDecision support, not legal advice. Verify against the "
          "original wording above.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clausetrace",
        description="ClauseTrace — traceable contract reasoning over an NDA "
                    "knowledge graph (SelfGraph + HydraDB), with a fair "
                    "vector-RAG baseline arm.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="list contracts and hypotheses in a split")
    p_list.add_argument("--split", default="dev",
                        choices=["train", "dev", "test"])
    p_list.add_argument("--data", default=str(DEFAULT_DATA),
                        help="path to contract-nli.zip")
    p_list.add_argument("--limit", type=int, default=20,
                        help="max contracts to print")
    p_list.set_defaults(func=cmd_list)

    p_ask = sub.add_parser("ask", help="ask one hypothesis about one contract")
    p_ask.add_argument("--split", default="dev",
                       choices=["train", "dev", "test"])
    p_ask.add_argument("--contract", required=True,
                       help="contract id (see `list`)")
    p_ask.add_argument("--hypothesis", required=True,
                       help="hypothesis id, e.g. nda-19 (see `list`)")
    p_ask.add_argument("--arm", default="graph", choices=["graph", "vector"],
                       help="retrieval arm (default: graph)")
    p_ask.add_argument("--data", default=str(DEFAULT_DATA),
                       help="path to contract-nli.zip")
    p_ask.add_argument("--json", action="store_true",
                       help="machine-readable output")
    p_ask.set_defaults(func=cmd_ask)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
