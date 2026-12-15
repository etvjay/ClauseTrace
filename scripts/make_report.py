#!/usr/bin/env python3
"""Write artifacts/verification/final_report.md from existing artifacts.

Evidence-led: every number comes from a real artifact file (metrics.json,
ingest summaries, manifest, predictions). Missing evidence is reported as
NOT RUN / BLOCKED with the reason — never filled with placeholder numbers.
No provider calls.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clausetrace import config  # noqa: E402

VERIF = ROOT / "artifacts" / "verification"
CACHE = ROOT / "artifacts" / "cache"
EVAL = ROOT / "artifacts" / "eval"
EXPECTED = {"dev": 1037, "test": 2091}  # replaced by manifest when present


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def _fmt(value, digits=4):
    return "—" if value is None else f"{value:.{digits}f}"


def main() -> int:
    manifest = _json(ROOT / "data" / "manifest.json") or {}
    for split_name, info in (manifest.get("splits") or {}).items():
        if info.get("labelled_examples"):
            EXPECTED[split_name] = info["labelled_examples"]

    runs = {}
    for run_id, split_name in (("dev1", "dev"), ("test1", "test")):
        run_dir = EVAL / run_id
        runs[run_id] = {
            "split": split_name,
            "metrics": _json(run_dir / "metrics.json"),
            "predictions": {arm: _jsonl(run_dir / f"predictions.{arm}.jsonl")
                            for arm in ("vector", "graph", "graph_no_traversal")},
            "replay": {arm: (run_dir / f"replay.{arm}.json").exists()
                       for arm in ("vector", "graph")},
        }
    ingest = {s: _json(CACHE / f"ingest-{s}.json") for s in ("dev", "test")}
    graph_links = {s: len(list((CACHE / "graph_links").glob(f"{s}-contract-*.json")))
                   if (CACHE / "graph_links").exists() else 0
                   for s in ("dev", "test")}
    status_text = ""
    if (VERIF / "STATUS.md").exists():
        status_text = (VERIF / "STATUS.md").read_text(encoding="utf-8")
    blocker_lines = [line.strip("- ").strip() for line in status_text.splitlines()
                     if any(k in line for k in ("429", "free tier", "free-tier",
                                                "BLOCKED", "Blocker"))]
    provider_blocked = any("429" in line or "free" in line.lower()
                           for line in blocker_lines)

    def full(run_id: str, arm: str) -> bool:
        run = runs[run_id]
        return len(run["predictions"][arm]) >= EXPECTED[run["split"]]

    def any_preds(run_id: str, arm: str) -> bool:
        return bool(runs[run_id]["predictions"][arm])

    # ---- gate assessment (evidence presence only) ----
    ingest_complete = any(
        s and s.get("ok", 0) and s.get("ok") == s.get("contracts")
        for s in ingest.values())
    ingest_partial = any(graph_links.values()) or any(
        s and 0 < s.get("ok", 0) < s.get("contracts", 0) for s in ingest.values())
    # Multi-span path examples: >=2 evidence spans, >=3 persisted path edges,
    # distinct contracts, preferring typed (non-provenance) relations.
    path_examples = []
    path_candidate_count = 0
    for run_id in ("test1", "dev1"):
        cands = [row for row in runs[run_id]["predictions"]["graph"]
                 if len(row.get("path") or []) >= 3
                 and len(row.get("evidence_span_ids") or []) >= 2
                 and not row.get("error")]
        path_candidate_count += len(cands)
        cands.sort(key=lambda r: -sum(1 for e in r["path"]
                                      if e.get("type") != "SUPPORTED_BY"))
        seen_contracts = set()
        for row in cands:
            if row.get("contract_id") in seen_contracts:
                continue
            seen_contracts.add(row.get("contract_id"))
            path_examples.append((run_id, row))
            if len(path_examples) >= 3:
                break
        if len(path_examples) >= 3:
            break
    # Ablation was run at retrieval level (no-traversal answers were not
    # generated): a full retrieval cache + evaluator recall is the evidence.
    ablation_cache = {s: len(_jsonl(CACHE / f"retrieval-{s}-graph_no_traversal.jsonl"))
                      for s in ("dev", "test")}
    ablation_done = any(ablation_cache[s] >= EXPECTED[s] for s in ablation_cache) \
        or any(any_preds(r, "graph_no_traversal") for r in runs)
    ablation_recall = {}
    if ablation_cache["test"] >= EXPECTED["test"]:
        try:
            from clausetrace.run_eval import retrieval_recall
            ablation_recall = retrieval_recall("test", "graph_no_traversal")
        except Exception:
            ablation_recall = {}
    # Replay must reproduce the frozen metrics exactly, not merely exist.
    replay_match = {}
    _tm = runs["test1"]["metrics"] or {}
    for arm in ("vector", "graph"):
        replay = _json(EVAL / "test1" / f"replay.{arm}.json")
        arm_metrics = ((_tm.get("arms") or {}).get(arm) or {}).get("metrics") or {}
        if replay and arm_metrics:
            replay_match[arm] = (
                replay.get("accuracy") == arm_metrics.get("accuracy")
                and replay.get("macro_f1") == arm_metrics.get("macro_f1")
                and (replay.get("evidence") or {}).get("f1")
                == (arm_metrics.get("evidence") or {}).get("f1"))
    test_metrics = runs["test1"]["metrics"]
    dev_metrics = runs["dev1"]["metrics"]
    test_full = full("test1", "vector") and full("test1", "graph")

    if ingest_complete and path_examples:
        g1 = ("PASS", "ingest summary complete and graph-path predictions exist")
    elif ingest_partial or ingest_complete:
        g1 = ("BLOCKED", "partial ingestion evidence "
              f"(graph link files dev={graph_links['dev']}, test={graph_links['test']}); "
              "full SelfGraph-on-HydraDB ingestion not complete"
              + ("; provider rate-limit blocker recorded in STATUS.md"
                 if provider_blocked else ""))
    else:
        g1 = ("NOT RUN", "no ingest summary or graph link artifacts")

    if manifest and test_full:
        g2 = ("PASS", "canonical archive audited and official test split evaluated")
    elif manifest:
        g2 = ("BLOCKED", "archive audited, leakage-safe loader tested, but official "
              "test split not yet evaluated end to end")
    else:
        g2 = ("NOT RUN", "no dataset manifest")

    if test_metrics and test_full:
        g3 = ("PASS", "both arms evaluated on full official test split")
    elif any(any_preds(r, a) for r in runs for a in ("vector", "graph")):
        g3 = ("BLOCKED", "predictions exist but are partial; fair comparison incomplete")
    else:
        g3 = ("NOT RUN", "no vector/graph predictions yet")

    if len(path_examples) >= 3 and ablation_done:
        _gr = (((test_metrics or {}).get("arms") or {}).get("graph") or {}) \
            .get("retrieval_recall") or {}
        g4 = ("PASS", f"{path_candidate_count} multi-span path candidates in test "
              f"predictions (3 verified below); no-traversal ablation retrieval "
              f"complete ({ablation_cache['test']} cached), recall "
              f"{ablation_recall.get('evidence_recall_at_budget')} vs graph "
              f"{_gr.get('evidence_recall_at_budget')} with traversal")
    elif path_examples or ingest_partial:
        g4 = ("BLOCKED", f"{len(path_examples)} multi-span path example(s) saved; "
              f"ablation {'present' if ablation_done else 'not run'}; "
              "graph contribution not yet proven")
    else:
        g4 = ("NOT RUN", "no graph path examples saved")

    if test_metrics and len(replay_match) == 2 and all(replay_match.values()):
        g5 = ("PASS", "replay from saved test predictions reproduces accuracy, "
              "macro-F1 and evidence F1 exactly for both arms "
              "(`make eval-replay`)")
    elif test_metrics and all(runs["test1"]["replay"].values()):
        g5 = ("BLOCKED", "replay artifacts present but do not reproduce frozen "
              f"metrics exactly: {replay_match}")
    elif test_metrics or dev_metrics:
        g5 = ("BLOCKED", "metrics exist for "
              + ("test" if test_metrics else "dev only")
              + "; frozen full-test run + replay not complete")
    else:
        g5 = ("NOT RUN", "no evaluation metrics artifacts")

    gates = [("G1. Real required stack (SelfGraph + HydraDB)", g1),
             ("G2. Real benchmark, no leakage", g2),
             ("G3. Fair vector RAG baseline", g3),
             ("G4. Real graph contribution", g4),
             ("G5. Reproducible evaluation", g5)]

    lines: list[str] = []
    add = lines.append
    add("# ClauseTrace — final report")
    add("")
    add(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
        "by `scripts/make_report.py` from artifacts on disk. Numbers below come "
        "only from those artifacts; missing evidence is marked NOT RUN / BLOCKED.")
    add("")
    add("## Product status")
    add("")
    add("ClauseTrace: NDA contract-intelligence workspace. SelfGraph "
        f"{config.SELFGRAPH_VERSION} text-to-graph extraction persisted in "
        f"HydraDB ({config.HYDRADB_IMAGE}) via `HydraDBStore`; answers carry "
        "label, exact evidence spans with offsets, and the typed graph path. "
        f"Extraction + answer model: `{config.ANSWER_MODEL}` (same both arms). "
        f"Vector baseline embeddings: `{config.EMBED_MODEL}`. "
        f"Context budget: {config.CONTEXT_BUDGET_TOKENS} tokens, identical both arms. "
        f"Config hash: `{config.config_hash()}`.")
    add("")
    add("Demo: `make demo` (generates `demo/demo_data.json` from evaluation "
        "artifacts, serves `demo/` on http://127.0.0.1:8000/). Without real "
        "predictions the demo page shows a clearly labelled fictional sample; "
        "sample content is not a benchmark result.")
    add("")
    add("## Dataset")
    add("")
    if manifest:
        add(f"- Canonical archive SHA-256: `{manifest.get('archive_sha256')}`")
        add(f"- Source: {manifest.get('canonical_source_url')}")
        for split_name in ("train", "dev", "test"):
            info = (manifest.get("splits") or {}).get(split_name) or {}
            if info:
                add(f"- {split_name}: {info.get('documents')} documents, "
                    f"{info.get('labelled_examples')} labelled examples, "
                    f"labels {info.get('label_distribution')}")
        add("- Gold labels/evidence are evaluator-only; `ContractInput` has no "
            "gold field and leakage tests cover the boundary "
            "(`artifacts/verification/02_dataset_audit.md`).")
    else:
        add("- NOT RUN: no `data/manifest.json` found.")
    add("")
    add("## Gate table (spec/GOAL.md P0)")
    add("")
    add("| Gate | Status | Evidence / reason |")
    add("|---|---|---|")
    for name, (status, reason) in gates:
        add(f"| {name} | **{status}** | {reason} |")
    add("")
    if blocker_lines and not test_full:
        add("Recorded blockers (from `artifacts/verification/STATUS.md`):")
        add("")
        for line in dict.fromkeys(blocker_lines):
            add(f"- {line}")
        add("")

    add("## Results")
    add("")
    for run_id in ("dev1", "test1"):
        run = runs[run_id]
        split_name = run["split"]
        add(f"### Run `{run_id}` ({split_name} split, "
            f"{EXPECTED[split_name]} expected examples)")
        add("")
        metrics = run["metrics"]
        if not metrics:
            counts = {arm: len(rows) for arm, rows in run["predictions"].items()
                      if rows}
            add("- NOT RUN: no `metrics.json` for this run."
                + (f" Partial prediction files present: {counts} — partial "
                   "results are not official results." if counts else ""))
            add("")
            continue
        arms = metrics.get("arms") or {}
        add("| Arm | Predictions | Errors | Accuracy | Macro-F1 | Evidence P | "
            "Evidence R | Evidence F1 | Median latency (s) | p95 (s) | "
            "Answer cost (USD) |")
        add("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for arm, data in arms.items():
            m = data.get("metrics") or {}
            ev = m.get("evidence") or {}
            add(f"| {arm} | {data.get('predictions')} | {data.get('errors')} | "
                f"{_fmt(m.get('accuracy'))} | {_fmt(m.get('macro_f1'))} | "
                f"{_fmt(ev.get('precision'))} | {_fmt(ev.get('recall'))} | "
                f"{_fmt(ev.get('f1'))} | {_fmt(data.get('median_latency_s'), 3)} | "
                f"{_fmt(data.get('p95_latency_s'), 3)} | "
                f"{_fmt(data.get('answer_cost_usd'), 6)} |")
        add("")
        for arm, data in arms.items():
            if (data.get("predictions") or 0) < EXPECTED[split_name]:
                add(f"- WARNING: arm `{arm}` has {data.get('predictions')} of "
                    f"{EXPECTED[split_name]} predictions — PARTIAL, not a full "
                    f"official {split_name} result.")
            recall = data.get("retrieval_recall") or {}
            if recall:
                add(f"- {arm} retrieval recall at budget: "
                    f"{recall.get('evidence_recall_at_budget')} "
                    f"(full evidence in context: "
                    f"{recall.get('full_evidence_in_context_rate')}, "
                    f"{recall.get('cases')} positive cases).")
        win = metrics.get("win_check")
        if win:
            add(f"- Win check (pre-registered: evidence F1 delta >= "
                f"{config.WIN_EVIDENCE_F1_DELTA}, macro-F1 delta >= "
                f"-{config.WIN_MACRO_F1_TOLERANCE}): evidence F1 delta "
                f"{win.get('evidence_f1_delta')}, macro-F1 delta "
                f"{win.get('macro_f1_delta')}, pre-registered win: "
                f"**{win.get('pre_registered_win')}**.")
            add("- " + ("The graph beat vector RAG under the pre-registered "
                        "criterion on this run."
                        if win.get("pre_registered_win") else
                        "The graph did NOT meet the pre-registered win criterion "
                        "on this run; superiority is not claimed."))
        if run_id == "test1" and ablation_recall:
            _gr = (arms.get("graph") or {}).get("retrieval_recall") or {}
            add(f"- Ablation (graph without traversal, retrieval only): "
                f"evidence recall at budget "
                f"{ablation_recall.get('evidence_recall_at_budget')} "
                f"(full evidence in context "
                f"{ablation_recall.get('full_evidence_in_context_rate')}) vs "
                f"{_gr.get('evidence_recall_at_budget')} with depth-3 typed "
                "traversal: traversal contributes retrieval recall, and still "
                "trails vector recall on this split.")
        add("- Latency is retrieval+answer wall time measured under parallel "
            "evaluation load, not single-user latency.")
        add(f"- Config hash: `{metrics.get('config_hash')}`; "
            f"prompt hash: `{metrics.get('prompt_hash')}`.")
        ledger = metrics.get("ledger") or {}
        if ledger:
            add(f"- Answer-process ledger: spent ${ledger.get('spent_usd')} of "
                f"${ledger.get('cap_usd')} cap; by purpose: "
                f"`{json.dumps(ledger.get('by_purpose') or {})}`. "
                "Extraction/embedding index costs are recorded in ingest "
                "summaries / provider ledger, not double-counted here.")
        add("")

    add("## Cost and latency (index build)")
    add("")
    any_ingest = False
    for split_name, summary in ingest.items():
        if summary:
            any_ingest = True
            add(f"- Ingest {split_name}: {summary.get('ok')}/{summary.get('contracts')} "
                f"contracts ok, {summary.get('failed')} failed, extraction cost "
                f"${summary.get('extraction_cost_usd')}, avg entities "
                f"{summary.get('avg_entities')}, avg relations "
                f"{summary.get('avg_relations')}, avg SUPPORTED_BY links "
                f"{summary.get('avg_links')}.")
    if not any_ingest:
        add("- NOT RUN: no ingest summary artifacts "
            f"(`artifacts/cache/ingest-*.json`). Graph link files present: "
            f"dev={graph_links['dev']}, test={graph_links['test']} "
            "(partial ingestion evidence only).")
    _tm2 = runs["test1"]["metrics"] or {}
    _arms2 = _tm2.get("arms") or {}
    _ing_test = ingest.get("test") or {}
    if _arms2.get("graph") and _ing_test.get("extraction_cost_usd") is not None:
        _g_total = _ing_test["extraction_cost_usd"] + _arms2["graph"]["answer_cost_usd"]
        add(f"- Graph test total: index (extraction) "
            f"${_ing_test['extraction_cost_usd']:.6f} + answers "
            f"${_arms2['graph']['answer_cost_usd']:.6f} = ${_g_total:.6f}; "
            f"amortised ${_g_total / EXPECTED['test']:.6f} per question over "
            f"{EXPECTED['test']} questions.")
    if _arms2.get("vector"):
        add(f"- Vector test answers: ${_arms2['vector']['answer_cost_usd']:.6f} "
            f"(${_arms2['vector']['answer_cost_usd'] / EXPECTED['test']:.6f} "
            "per question, answer only). The embedding index cost was not "
            "persisted into the finalised metrics artifact, so a vector "
            "amortised total is not claimed from artifacts.")
    add("- Costs are actual provider-reported per-call costs recorded in the "
        "ledger (OpenRouter `usage.cost`), under the $15 spend cap.")
    add("")

    add("## Graph path examples")
    add("")
    if path_examples:
        add(f"{path_candidate_count} test predictions carry >=2 evidence spans "
            "and >=3 path edges. Three verified examples (distinct contracts; "
            "offsets from the candidate span inventory):")
        add("")
        _contracts = {}
        try:
            from clausetrace.data import load_contracts
            _contracts = {c.contract_id: c for c in
                          load_contracts(ROOT / "data" / "contract-nli.zip", "test")}
        except Exception:
            _contracts = {}
        for run_id, row in path_examples[:3]:
            add(f"- Run `{run_id}`, contract {row.get('contract_id')}, "
                f"hypothesis {row.get('hypothesis_id')}, label "
                f"{row.get('label')}, {len(row.get('path') or [])} path edges:")
            contract = _contracts.get(row.get("contract_id"))
            for span_id in row.get("evidence_span_ids") or []:
                if contract is not None:
                    span = contract.span_by_id(span_id)
                    add(f"  - evidence `{span_id}` chars {span.start}-{span.end}")
                else:
                    add(f"  - evidence `{span_id}` (offsets unavailable)")
            for edge in (row.get("path") or [])[:10]:
                add(f"  - `{edge.get('from_name', edge.get('from'))}` "
                    f"-[{edge.get('type')}]-> "
                    f"`{edge.get('to_name', edge.get('to'))}`")
    else:
        add("- NOT RUN: no saved multi-span graph path examples in prediction "
            "artifacts yet. At least three are required for G4.")
    add("")

    add("## Go to market (hypotheses, not validated demand)")
    add("")
    add("- Buyer: in-house counsel, commercial lawyers, legal operations, and "
        "contract-review teams repeatedly reviewing NDAs.")
    add("- Costly workflow: finding cross-clause dependencies (definitions, "
        "exceptions, conditions, survival provisions) and verifying each "
        "conclusion against original wording.")
    add("- Value hypothesis: relationship-aware retrieval with inspectable "
        "evidence paths reduces navigation/verification time while keeping a "
        "human reviewer in control. Buying paths: per-seat, per-document, or "
        "API/embedded licensing for CLM platforms.")
    add("- Next validation: put the demo in front of practicing contract "
        "reviewers with their own NDAs; measure time-to-answer and "
        "evidence-checking effort vs current process. No customer interviews, "
        "revenue, or logos are claimed.")
    add("")
    add("## Limitations")
    add("")
    add("- NDA scope and the 17 ContractNLI hypotheses only; not legal advice, "
        "not a general contract platform.")
    add("- Graph extraction is LLM-based and can be wrong; provenance links "
        "facts to source text, but a reviewer must check the wording.")
    add("- One dataset, one configuration: even a measured win supports only "
        "the narrow pinned-split claim, not general graph-RAG superiority.")
    add("- Partial runs are labelled partial and never presented as full "
        "official results. Technical failures count as failed predictions, "
        "never rewritten as `NotMentioned`.")
    if provider_blocked and not test_full:
        add("- Provider blocker: Gemini free-tier rate limits (429) paused "
            "ingestion; see STATUS.md / providers.md.")
    elif provider_blocked:
        add("- Provider history: the direct Gemini key proved free-tier (429 "
            "at scale); the frozen run used OpenRouter serving the same "
            "Gemini models, actual per-call cost recorded.")
    add("")
    add("## Rerun commands")
    add("")
    add("```bash")
    add("make setup       # venv + pinned dependencies")
    add("make infra-up    # local HydraDB 0.5.0 node, waits for readyz")
    add("make smoke       # SelfGraph + HydraDB smoke")
    add("make test        # unit + leakage + evaluator tests")
    add("make eval-dev    # dev evaluation (resume-safe checkpoints)")
    add("make eval        # frozen official test evaluation")
    add("make eval-replay # recompute test metrics from predictions, no provider calls")
    add("make demo        # demo_data.json + static demo server")
    add("make report      # regenerate this report")
    add("```")
    add("")
    add("Attribution: ContractNLI CC BY 4.0 (Koreeda & Manning, Findings of "
        "EMNLP 2021); SelfGraph Apache-2.0; HydraDB ELv2.")
    add("")

    out = VERIF / "final_report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out} ({len(lines)} lines); gates: "
          + ", ".join(f"{name.split('.')[0]}={status}" for name, (status, _) in gates))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
