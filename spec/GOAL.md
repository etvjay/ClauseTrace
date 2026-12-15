# GOAL.md — Definition of Done and Acceptance Gates

## North-star goal

Deliver a working, demoable contract-intelligence product whose core answer path is powered by **SelfGraph backed by HydraDB**, and provide a reproducible, fair comparison against vector RAG on the **official ContractNLI test split**.

The work is complete only when the product, graph, benchmark, and evidence all agree. A polished UI without a valid evaluation is incomplete. A benchmark script without a real HydraDB graph is incomplete.

## P0 — hard acceptance gates

### G1. Real required stack

- [ ] SelfGraph is installed and its exact version is pinned.
- [ ] HydraDB server is running at version 0.5.0 or later, with exact version recorded.
- [ ] Application creates/opens a `HydraDBStore` through SelfGraph.
- [ ] A smoke test writes real entities/relations through SelfGraph and reads/traverses them back from HydraDB.
- [ ] The graph path used in an answer is derived from persisted graph data, not an in-memory placeholder.
- [ ] No alternate graph database is used as a silent fallback.

**Proof required:** command output, integration test, HydraDB/SelfGraph version manifest, and a saved graph query/path artifact.

### G2. Real benchmark and no leakage

- [ ] Canonical ContractNLI archive is downloaded from the Stanford source and its SHA-256 is recorded.
- [ ] Official train/dev/test split files are identified and validated.
- [ ] Counts and label distribution are generated from the archive, not hard-coded.
- [ ] Both systems receive identical raw contract text and candidate span units.
- [ ] Gold labels/evidence are isolated in evaluator code and never passed to ingestion, retrieval, or LLM prompts.
- [ ] The official test split is used for the final reported result.

**Proof required:** dataset manifest, split audit, leakage tests, and per-contract input hashes for both systems.

### G3. Fair vector RAG baseline

- [ ] A working vector baseline retrieves from the same contract and same source span inventory.
- [ ] Both arms use the same answer LLM, prompt format, output schema, and decoding settings.
- [ ] Both arms use the same retrieval context-token budget.
- [ ] Cost includes embedding/indexing and graph extraction/indexing, not only answer calls.
- [ ] Query and end-to-end latency are measured under equivalent conditions.

**Proof required:** machine-readable config equality check and baseline integration test.

### G4. Real graph contribution

- [ ] SelfGraph extracts a useful legal graph from contract text.
- [ ] Typed relations connect at least two distinct source spans for multi-clause reasoning examples.
- [ ] The query path uses bounded graph traversal, not only nearest-neighbour passage retrieval.
- [ ] All displayed evidence and graph edges preserve original source provenance.
- [ ] At least three graph-path examples are saved for the demo/report.
- [ ] A graph traversal ablation is run where feasible.

**Proof required:** graph JSON/queries, path traces, source references, and ablation or equivalent contribution evidence.

### G5. Reproducible evaluation

- [ ] `make eval-dev` runs the development evaluation.
- [ ] `make eval` runs the frozen official test evaluation and writes all reported metrics.
- [ ] `make eval-replay` (or an equivalent deterministic replay command) recomputes metrics from saved predictions without contacting the provider.
- [ ] Each run records commit, environment, dataset checksum, model IDs, prompt/schema/config hashes, and timestamps.
- [ ] Accuracy, macro-F1, evidence precision/recall/F1, cost, and latency are reported.
- [ ] The report states clearly whether the graph beat vector RAG.

**Proof required:** successful command logs, complete run artifact directory, checksums, and final report.

## P1 — demo acceptance

- [ ] A reviewer can select a real NDA and ask a benchmark hypothesis.
- [ ] The UI returns the three-class label, concise rationale, evidence quotes, and graph path.
- [ ] Clicking a citation opens the original source text at the correct span.
- [ ] Missing retrieval/provenance is shown as `Needs human review`, not disguised as `NotMentioned`.
- [ ] Demo instructions work from a clean environment using documented commands.
- [ ] A short demo recording or reproducible demo script exists.

## P2 — hackathon presentation

- [ ] README explains the problem, architecture, benchmark, and measured results.
- [ ] A concise GTM statement identifies the legal buyer, costly workflow, and value hypothesis.
- [ ] Dataset attribution and project dependency licenses are documented.
- [ ] Limitations and negative results are disclosed.

## Quantitative target versus verified result

The project target is to demonstrate a meaningful gain from relationship-aware retrieval without hiding cost or latency. Before the final test run, pre-register a practical win condition using dev results only:

- Primary: graph evidence F1 improves by at least **3 absolute percentage points** over vector RAG.
- Guardrail: graph classification macro-F1 is no more than **1 absolute percentage point worse** than vector RAG.
- Operational disclosure: report the actual index-build cost, amortized per-question cost, median latency, and p95 latency. Do not conceal a material cost/latency trade-off.

This is a target, not a guaranteed outcome. If the graph does not meet it, report the actual result, do not alter the threshold after seeing test results, and do not claim superiority. A different pre-registered criterion may be chosen before the test run if dev evidence justifies it; record that decision in the frozen config.

## Release blocker rules

The submission is **not benchmark-verified** if any of the following occurs:

- no actual official test split;
- no real HydraDB backend;
- SelfGraph is not used for graph construction/retrieval;
- gold annotations enter the graph or prompt path;
- baseline and graph use different answer models or context budgets without an explicit protocol deviation;
- incomplete test results are presented as full official results;
- cost omits graph extraction/indexing or vector embedding/indexing;
- citations cannot be opened against original source text.

A blocker must be visible in the final status. Never convert `BLOCKED` into `PASS` for presentation.
