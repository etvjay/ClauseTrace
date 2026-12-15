# MILESTONES.md — Implementation Sequence

## Execution principle

Prioritize a valid experiment and real graph integration before visual polish. The hackathon brief weights engineering and go-to-market equally, but the differentiating engineering claim must be supported by evidence. Do not build a broad product before the evaluation pipeline exists.

Each milestone has an exit gate. A milestone is not complete because code was written; it is complete when its proof artifact exists and the corresponding command passes.

## M0 — Repository and environment reconnaissance

**Purpose:** Understand the actual workspace before changing it.

Tasks:
- inspect working directory, repository state, project instructions (`AGENTS.md`, `README`, existing tests), language/runtime, and installed tools;
- preserve all pre-existing modified/untracked files; do not reset, clean, or overwrite unrelated work;
- inspect current HydraDB and SelfGraph docs plus installed package APIs;
- select a minimal runtime/UI based on what is already present; if no app exists, prefer a small Python API plus a minimal Streamlit UI or a clean CLI over a new complex frontend;
- identify whether a compatible LLM provider and embedding provider are already configured, without printing secrets;
- establish a bounded cost policy before making paid requests.

Exit evidence:
- `artifacts/verification/00_environment.md`;
- runtime and dependency version manifest;
- cleanly documented list of blockers and existing workspace changes.

## M1 — HydraDB + SelfGraph vertical slice

**Purpose:** Prove the required technology stack works before building the product around it.

Tasks:
- start a supported HydraDB version (>= 0.5.0) using the current official setup instructions;
- pin the tested HydraDB and SelfGraph versions;
- configure SelfGraph's `HydraDBStore` using the installed SDK's verified API;
- define a small contract ontology;
- ingest one real ContractNLI contract or a labelled synthetic fixture with gold labels excluded;
- verify nodes, typed relations, source references, retrieval, and a bounded relationship path;
- query persisted graph data again after closing/reopening the client.

Exit evidence:
- passing HydraDB/SelfGraph integration test;
- graph node/edge inventory;
- one saved path trace linking at least two source spans;
- `artifacts/verification/01_graph_smoke.md`.

**Stop condition:** If the required backend cannot be made real, record `BLOCKED`. Do not swap in SQLite, Kuzu, Neo4j, or a fake graph to make the demo appear complete.

## M2 — ContractNLI data loader and leakage-safe evaluator

**Purpose:** Establish the official benchmark and isolate gold data.

Tasks:
- download the canonical Stanford archive;
- inspect exact archive layout and split files;
- calculate SHA-256 and generate split/count/label manifests;
- validate every document, 17 hypotheses, annotation set, evidence span index, and character boundary;
- define a shared source-span representation using the candidate span inventory;
- separate ingestion records from evaluator-only gold annotations at the code/API boundary;
- add tests for no gold-field propagation and byte-identical inputs across systems.

Exit evidence:
- dataset manifest and archive checksum;
- split audit;
- leakage tests passing;
- `artifacts/verification/02_dataset_audit.md`.

## M3 — Fair vector RAG baseline

**Purpose:** Build a real comparator before tuning the graph system.

Tasks:
- choose and pin one embedding model;
- embed the candidate source spans, filtered by contract ID;
- implement vector retrieval with a configurable top-k and token budget;
- implement the shared answer prompt and strict structured output validation;
- record retrieval IDs, model tokens, timing, cost, and raw predictions;
- run a small fixture test, then the dev split.

Exit evidence:
- `make baseline-smoke` passes;
- dev predictions and metrics exist;
- config proves model, prompt, and token-budget values;
- `artifacts/verification/03_vector_baseline.md`.

## M4 — ClauseTrace graph ingestion and retrieval

**Purpose:** Make the graph route genuinely different from vector similarity.

Tasks:
- define schema/ontology for documents, source spans, clauses, parties, defined terms, obligations, exceptions, conditions, and durations;
- ingest the same contract text/source-span inventory through SelfGraph;
- preserve source offsets and exact original quotes;
- use SelfGraph retrieval and a bounded typed traversal supported by the pinned release;
- produce machine-verifiable paths with node IDs, edge IDs, and source-span IDs;
- apply the same context-token budget and answer model as vector RAG;
- reject unsupported evidence IDs and nonexistent graph edges.

Exit evidence:
- graph ingestion manifest;
- at least three saved multi-span paths from real contracts;
- graph smoke and answer-validation tests passing;
- `artifacts/verification/04_graph_retrieval.md`.

## M5 — Development evaluation and controlled iteration

**Purpose:** Improve the graph approach without test leakage.

Tasks:
- run `make eval-dev` for vector and graph routes;
- inspect errors by hypothesis, label, evidence-span count, and multi-span cases;
- compare graph with/without traversal if feasible;
- tune ontology, retrieval depth, context packing, and prompts only on train/dev;
- preserve every experiment and configuration hash;
- estimate final test cost and latency before authorizing the full test run.

Exit evidence:
- dev report and experiment table;
- selected configuration and pre-registered win criterion;
- cost estimate and configured budget;
- `artifacts/verification/05_dev_results.md`.

## M6 — Freeze and official test evaluation

**Purpose:** Produce the principal hackathon evidence.

Tasks:
- freeze code commit, prompt, ontology, retrieval parameters, model IDs, decoding, and dataset checksum;
- hash the frozen configuration;
- run the entire official test split for both arms under equal controls;
- generate classification, evidence, cost, and latency metrics;
- run `make eval-replay` and confirm the metrics agree with the original run;
- do not tune from test results.

Exit evidence:
- frozen run manifest;
- full test predictions for both systems;
- metrics/cost/latency files;
- replay verification;
- `artifacts/verification/06_official_test.md`.

## M7 — Demo, GTM, and submission packaging

**Purpose:** Make the result understandable and inspectable.

Tasks:
- build the smallest credible contract review UI or CLI demo;
- show an actual contract, actual question, actual answer, source evidence, and graph path;
- show the vector-versus-graph result table and cost/latency trade-off;
- write setup, evaluation, and demo instructions;
- write a buyer/problem/value/next-validation GTM section;
- record a short demo or provide a deterministic demo script;
- run all final checks from a clean process.

Exit evidence:
- demo run instructions and recording/script;
- final README and benchmark report;
- attribution/license notes;
- submission checklist marked with evidence links.

## Critical path and scope cuts

If time is short, keep this order:

1. real HydraDB + SelfGraph;
2. official dataset audit and leakage-safe loader;
3. vector baseline;
4. graph retrieval with valid evidence paths;
5. full benchmark and cost/latency report;
6. simple UI;
7. visual polish and extras.

Cut in this order: upload support, graph animation, user accounts, fancy visualisations, multi-contract search, and non-benchmark features. Do not cut the official test split, fair baseline, gold-leakage protections, graph backend requirement, or cost/latency accounting.

## Suggested compressed run plan

Use the remaining time before the event deadline, not an arbitrary multi-day sprint. Reserve a large block for the full test run and final packaging. A practical allocation is:

- 10%: M0 environment and compatibility;
- 15%: M1–M2 graph smoke and dataset audit;
- 20%: M3–M4 baseline and graph route;
- 20%: M5 dev iteration and freeze;
- 25%: M6 official test run and replay;
- 10%: M7 demo and submission.

If a milestone overruns, cut lower-priority product scope rather than skipping verification.
