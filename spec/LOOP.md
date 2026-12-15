# LOOP.md — One-Shot Agent Execution and Verification Loop

## 1. Purpose

This document defines how the coding agent must execute the build. “One-shot” means one uninterrupted, end-to-end execution instruction that plans, implements, tests, evaluates, repairs, freezes, and packages the project. It does **not** mean skipping checks or pretending a blocked stage passed.

The agent must continue without asking for routine approval or stopping after writing a plan. It must pause only for a genuinely external blocker that cannot be resolved safely from the workspace, such as missing credentials/authorization for paid inference, missing network access to the official dataset, or an unavailable HydraDB runtime.

## 2. Operating rules

1. **Inspect before modifying.** Read repository instructions, current code, dependency manifests, and git status. Preserve pre-existing user changes and untracked files.
2. **No destructive cleanup.** Never run `git reset --hard`, `git clean -fdx`, broad `rm -rf`, or overwrite unknown files. Do not rewrite history or push without explicit authorization.
3. **No fake compliance.** HydraDB must be the real graph backend and SelfGraph must be used for graph construction/retrieval. No substitute database, mock graph, fabricated score, or hard-coded graph path may be presented as real.
4. **No benchmark leakage.** Gold labels and gold evidence are evaluator-only. Never use them in indexing, extraction, retrieval, prompt construction, ontology tuning, or test-driven revisions.
5. **No secret disclosure.** Detect credential presence without printing values. Never log API keys, authorization headers, or full secret-bearing environment dumps.
6. **No unbounded spend.** Inspect existing provider/budget configuration. Run a tiny cost/latency smoke call first. Do not purchase credits, alter billing, or make unbounded paid calls. If no authorized spend limit is present, continue all non-billable work and mark live inference/full evaluation `BLOCKED` rather than spending silently.
7. **Pin dependencies.** Inspect official docs and installed APIs; pin exact versions actually tested. Do not copy unverified method signatures from this specification.
8. **Tests follow implementation.** Add focused tests for each behavior and run them immediately. Fix failures before advancing.
9. **Keep a proof trail.** Every milestone produces a report, command log, test result, or machine-readable artifact under `artifacts/verification/`.
10. **Tell the truth.** Distinguish `PASS`, `FAIL`, `BLOCKED`, and `NOT RUN`. Partial test results are never full official benchmark results.

## 3. Required state files

Create or update the following as work progresses:

```text
artifacts/verification/
  STATUS.md
  00_environment.md
  01_graph_smoke.md
  02_dataset_audit.md
  03_vector_baseline.md
  04_graph_retrieval.md
  05_dev_results.md
  06_official_test.md
  final_report.md
  command_log.txt
  test_results.txt
```

Also write machine-readable manifests under `artifacts/` for dataset, environment, configuration, and each evaluation run. Do not commit raw credentials or large downloaded datasets unless the repository's existing policy explicitly requires them.

`STATUS.md` must always show:

- current milestone;
- gates passed;
- gates blocked/failed/not run;
- exact next action;
- latest successful test command;
- location of supporting evidence.

## 4. Execution loop

Repeat the following loop for each milestone. Do not declare a milestone complete until its exit gate passes.

### Step A — Inspect

- Read `README.md`, `AGENTS.md`, local instructions, pyproject/package manifests, tests, and current git status.
- Verify current HydraDB and SelfGraph documentation/package versions.
- Inspect source code and tests for the exact APIs to be used.
- Write down assumptions that need a probe.

### Step B — Define the smallest vertical slice

- State the behavior to implement.
- State the proof that will demonstrate it works.
- Add or identify the smallest automated test.
- Avoid introducing unrelated architecture or dependencies.

### Step C — Implement

- Make the smallest coherent code change.
- Preserve source text and provenance through every stage.
- Keep the graph path separate from the vector baseline.
- Keep gold annotations behind the evaluator boundary.

### Step D — Verify locally

Run, in order:

1. formatting/lint/type checks available in the project;
2. focused unit test;
3. focused integration test;
4. full relevant test suite;
5. command-level smoke test against actual services.

Record exact commands, exit codes, and concise output. Never write “tests pass” without command output or machine-readable evidence.

### Step E — Inspect the result, not just the exit code

Check:

- graph data actually persisted to HydraDB;
- graph retrieval returns real persisted entities/relations;
- all answer citations map to original source spans;
- graph paths contain only existing edges and nodes;
- vector and graph inputs have matching hashes;
- gold fields are absent from ingestion/retrieval/prompt payloads;
- baseline and graph use the same answer-model configuration and context budget;
- result counts cover the intended split;
- cost and latency data are complete.

### Step F — Repair

When a check fails:

1. capture the failing command and relevant trace;
2. locate the smallest root cause;
3. add a regression test;
4. patch the implementation;
5. rerun the failed test and all affected gates;
6. update the evidence report.

Do not paper over a failure with a broad exception handler, fake return value, hidden fallback, or weakened assertion. If the cause is external, mark `BLOCKED` and continue independent work.

### Step G — Freeze or advance

- If the milestone gate passes, record evidence and move to the next milestone.
- If it fails, repair or cut nonessential scope.
- Before the official test, freeze all test-affecting configuration and hashes.
- After official test results are inspected, do not tune and then continue describing that test as untouched/held-out.

## 5. Mandatory automated invariants

Create tests for these invariants, not only happy-path output:

### Backend invariants

- the application instantiates SelfGraph with `HydraDBStore`;
- a write through SelfGraph can be read back after reconnect;
- graph expansion queries persisted relationships;
- the app fails visibly if HydraDB is unavailable; it does not silently switch to SQLite/Kuzu/another graph store.

### Source/provenance invariants

- every displayed evidence item has a valid contract ID and source-span ID;
- offsets satisfy `0 <= start < end <= len(original_text)`;
- the quoted text exactly equals `original_text[start:end]` after only explicitly documented offset normalization;
- every graph edge in a displayed path exists in the persisted graph;
- every path used for a legal conclusion has source support.

### Benchmark invariants

- official split identifiers are unique and correctly loaded;
- test gold labels are only read by evaluator code;
- graph and vector receive the same contract text and candidate span list;
- both arms use the same answer model, prompt version, output schema, decoding settings, and context budget;
- no document outside the selected contract is retrieved;
- prediction count equals the number of benchmark examples in the evaluated split;
- malformed model output and provider failures are recorded as failed predictions, not rewritten as `NotMentioned`.

### Cost/latency invariants

- index-build usage is recorded separately for graph and vector routes;
- every provider call is associated with a model ID and token accounting;
- per-question latency is measured with the same clock boundary for both systems;
- amortization formula and assumed query volume are recorded;
- no result is labelled “measured cost” if it is merely a pricing estimate.

## 6. Evaluation loop

1. Run small offline fixtures for parsing, retrieval, output validation, and evidence alignment.
2. Run `make eval-dev` for both arms.
3. Inspect errors by hypothesis, class, and number/separation of gold evidence spans.
4. Adjust only on train/dev.
5. Run graph traversal ablation if feasible.
6. Estimate full test run time and cost from the dev run.
7. Freeze code, prompt, schema, model, retrieval settings, and dataset checksum.
8. Run `make eval` against the entire official test split.
9. Run `make eval-replay` from stored predictions and verify metric equality.
10. Generate report and inspect every claim against the actual artifact values.

The official test run must never be silently reduced to a sample. A partial run must be labelled `PARTIAL / NOT OFFICIAL FULL-SPLIT RESULT`.

## 7. Evidence-led completion report

At the end, produce `artifacts/verification/final_report.md` with:

- **Product status:** working demo, CLI-only, partial, or blocked;
- **Required stack:** actual SelfGraph version, actual HydraDB version, proof of `HydraDBStore` use;
- **Dataset:** official archive URL, checksum, split counts, test example count;
- **Fairness:** same model, same prompt, same source text, same context budget, and any deviations;
- **Results:** accuracy, macro-F1, per-class F1, evidence P/R/F1, median/p95 latency, index-build cost, query cost, and amortized cost;
- **Graph proof:** at least three actual source-backed paths and traversal-ablation result if run;
- **Reproducibility:** exact commands, commit, config hashes, artifacts, replay status;
- **GTM:** buyer, workflow, value hypothesis, and next validation step;
- **Blockers and limitations:** plainly stated;
- **Final gate table:** `PASS`, `FAIL`, `BLOCKED`, `NOT RUN` for every GOAL.md gate.

Never claim the graph beat vector RAG unless the final test metrics show it. Never claim full test coverage if any test examples were skipped.

## 8. Final command sequence

The project should expose these targets (or equivalent documented commands):

```bash
make setup
make infra-up
make smoke
make test
make eval-dev
make eval
make eval-replay
make demo
```

The agent must adapt commands to the actual implementation and ensure every documented command exists. `make eval` must rerun the full frozen evaluation and produce every number shown in the report. `make eval-replay` must re-evaluate saved predictions without paid model calls.

## 9. Completion condition

The one-shot task is complete only when:

- all P0 gates in `GOAL.md` are `PASS`, or any external blocker is explicitly `BLOCKED` with evidence;
- the final status makes no unsupported claims;
- the project can be rerun by another engineer from the README;
- the final report, demo path, and benchmark artifacts are present.

The agent must finish with a concise handoff that names the artifact paths, commands executed, verified results, and remaining blockers. No vague “implemented” summary.
