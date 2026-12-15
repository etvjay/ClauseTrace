# AGENT_BRIEF.md — One-Shot Build Instruction

> Paste this instruction to the coding agent with this entire specification folder available in the repository/workspace.

## Mission

Build **ClauseTrace**, the contract-intelligence MVP defined in `PRODUCT.md`, and produce the benchmark evidence defined in `OBJECTIVE.md` and `GOAL.md`. Execute the milestones in `MILESTONES.md` using the mandatory verification loop in `LOOP.md`.

Do not stop after planning. Inspect the workspace, implement the project, run tests, run the dev evaluation, freeze the final configuration, run the official test split if the required infrastructure and budget are available, package the demo, and write a truthful final report.

## Mandatory first actions

1. Read all six specification files in this folder.
2. Inspect the current repository instructions and `git status` before editing anything.
3. Preserve all existing changes and untracked files. Do not clean/reset the workspace.
4. Inspect the current official HydraDB and SelfGraph docs and the installed package APIs. Pin the exact tested versions.
5. Verify that SelfGraph's actual `HydraDBStore` works with the running HydraDB server. Do not use a substitute graph backend.
6. Download and audit ContractNLI from the canonical Stanford archive. Do not silently use a third-party mirror or invent a test split.

## Required build output

Implement the smallest complete product that can:

- load a real ContractNLI NDA;
- answer one of the benchmark hypotheses;
- use SelfGraph for text-to-graph construction and graph retrieval over HydraDB;
- show a real relationship path and the original source spans supporting it;
- run a fair vector RAG comparison with the same answer LLM and context budget;
- execute the benchmark from documented commands;
- report classification, evidence, cost, and latency results;
- expose a simple usable demo UI or, if the workspace/time makes that unsafe, a complete CLI demo.

Prefer existing project conventions. If the repository is empty, use the smallest stable Python application stack available. Do not create a large frontend/backend architecture for a hackathon MVP.

## Hard constraints

- HydraDB must be the real graph database, through SelfGraph's `HydraDBStore`.
- SelfGraph must perform actual graph construction and participate in retrieval.
- Vector search is allowed only for the baseline comparator.
- Both arms must use identical source text, candidate source spans, hypothesis text, answer model, answer prompt, decoding settings, and context-token budget.
- Gold annotations are evaluator-only and must never enter the graph, retrieval context, or prompts.
- Cost includes graph extraction and vector embedding/indexing, with transparent amortization.
- Never invent scores, model costs, customer evidence, or successful test output.
- Do not disclose secrets or run unbounded paid inference. Check for existing credentials and an explicit spend cap; if missing, complete all non-billable work and mark paid inference/full evaluation as `BLOCKED`.

## Execution policy

- Work milestone by milestone; do not skip exit gates.
- For each feature, add the smallest meaningful test before or alongside implementation.
- Run the relevant tests immediately, inspect actual data/results, fix failures, and rerun.
- Keep logs and evidence under `artifacts/verification/`.
- Use train/dev for all tuning. Freeze the final configuration before the official test run.
- If the graph fails to beat vector RAG, report the negative result honestly. Do not tune on official test labels or state that the graph won without metric evidence.
- If time becomes short, cut UI polish and optional features before cutting baseline fairness, official test integrity, provenance, or reproducibility.

## Required end-state report

Write `artifacts/verification/final_report.md` and make it the source of truth. Include:

- files/features created;
- actual SelfGraph/HydraDB versions and proof of the real backend;
- official dataset archive checksum and split counts;
- exact model/config/prompt hashes and fairness checks;
- tests and commands run with exit codes;
- full official test results or explicit reason they are blocked/partial;
- graph path evidence and ablation status;
- cost and latency breakdown;
- demo command and how to inspect an answer;
- buyer, workflow, value proposition, and unvalidated GTM assumptions;
- all `PASS`, `FAIL`, `BLOCKED`, and `NOT RUN` gates.

Finish with a short handoff containing exact paths and commands. Do not claim completion where the artifacts do not prove it.
