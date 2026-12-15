# ClauseTrace — final report

Generated 2026-12-15 00:55 UTC by `scripts/make_report.py` from artifacts on disk. Numbers below come only from those artifacts; missing evidence is marked NOT RUN / BLOCKED.

## Product status

ClauseTrace: NDA contract-intelligence workspace. SelfGraph 0.3.0 text-to-graph extraction persisted in HydraDB (ghcr.io/hydra-db/hydradb:0.5.0) via `HydraDBStore`; answers carry label, exact evidence spans with offsets, and the typed graph path. Extraction + answer model: `google/gemini-3.1-flash-lite` (same both arms). Vector baseline embeddings: `google/gemini-embedding-2`. Context budget: 1500 tokens, identical both arms. Config hash: `dbdc7cc07ae88044b4316ffa8bcdfd4904140ce10c2852dc030c3c9ee8b554ea`.

Demo: `make demo` (generates `demo/demo_data.json` from evaluation artifacts, serves `demo/` on http://127.0.0.1:8000/). Without real predictions the demo page shows a clearly labelled fictional sample; sample content is not a benchmark result.

## Dataset

- Canonical archive SHA-256: `e03fc77bbf8b53e2976a250e81d8a294bc3d5e5fb014521e477dee9340d6287b`
- Source: https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip
- train: 423 documents, 7191 labelled examples, labels {'Entailment': 3530, 'Contradiction': 841, 'NotMentioned': 2820}
- dev: 61 documents, 1037 labelled examples, labels {'Entailment': 519, 'Contradiction': 95, 'NotMentioned': 423}
- test: 123 documents, 2091 labelled examples, labels {'Entailment': 968, 'Contradiction': 220, 'NotMentioned': 903}
- Gold labels/evidence are evaluator-only; `ContractInput` has no gold field and leakage tests cover the boundary (`artifacts/verification/02_dataset_audit.md`).

## Gate table (spec/GOAL.md P0)

| Gate | Status | Evidence / reason |
|---|---|---|
| G1. Real required stack (SelfGraph + HydraDB) | **PASS** | ingest summary complete and graph-path predictions exist |
| G2. Real benchmark, no leakage | **PASS** | canonical archive audited and official test split evaluated |
| G3. Fair vector RAG baseline | **PASS** | both arms evaluated on full official test split |
| G4. Real graph contribution | **PASS** | 350 multi-span path candidates in test predictions (3 verified below); no-traversal ablation retrieval complete (2091 cached), recall 0.7775 vs graph 0.8078 with traversal |
| G5. Reproducible evaluation | **PASS** | replay from saved test predictions reproduces accuracy, macro-F1 and evidence F1 exactly for both arms (`make eval-replay`) |

## Results

### Run `dev1` (dev split, 1037 expected examples)

| Arm | Predictions | Errors | Accuracy | Macro-F1 | Evidence P | Evidence R | Evidence F1 | Median latency (s) | p95 (s) | Answer cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| vector | 1037 | 0 | 0.8187 | 0.7597 | 0.8440 | 0.6124 | 0.7098 | 11.780 | 14.795 | 0.593947 |
| graph | 1037 | 1 | 0.7927 | 0.7489 | 0.8396 | 0.5285 | 0.6487 | 31.900 | 49.788 | 0.603441 |

- vector retrieval recall at budget: 0.8998 (full evidence in context: 0.8583, 614 positive cases).
- graph retrieval recall at budget: 0.7622 (full evidence in context: 0.7492, 614 positive cases).
- Win check (pre-registered: evidence F1 delta >= 0.03, macro-F1 delta >= -0.01): evidence F1 delta -0.0611, macro-F1 delta -0.0108, pre-registered win: **False**.
- The graph did NOT meet the pre-registered win criterion on this run; superiority is not claimed.
- Latency is retrieval+answer wall time measured under parallel evaluation load, not single-user latency.
- Config hash: `dbdc7cc07ae88044b4316ffa8bcdfd4904140ce10c2852dc030c3c9ee8b554ea`; prompt hash: `ba3d8feaea74e93d7b154ed7115a9a17ad115a9974aeef0c8b55e17fe969dec7`.
- Answer-process ledger: spent $0.0 of $15.0 cap; by purpose: `{}`. Extraction/embedding index costs are recorded in ingest summaries / provider ledger, not double-counted here.

### Run `test1` (test split, 2091 expected examples)

| Arm | Predictions | Errors | Accuracy | Macro-F1 | Evidence P | Evidence R | Evidence F1 | Median latency (s) | p95 (s) | Answer cost (USD) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| vector | 2091 | 0 | 0.8283 | 0.7797 | 0.8630 | 0.5923 | 0.7025 | 15.227 | 19.059 | 1.171485 |
| graph | 2091 | 0 | 0.8101 | 0.7633 | 0.8469 | 0.5337 | 0.6548 | 26.638 | 37.799 | 1.207159 |

- vector retrieval recall at budget: 0.9122 (full evidence in context: 0.8788, 1188 positive cases).
- graph retrieval recall at budget: 0.8078 (full evidence in context: 0.782, 1188 positive cases).
- Win check (pre-registered: evidence F1 delta >= 0.03, macro-F1 delta >= -0.01): evidence F1 delta -0.0478, macro-F1 delta -0.0164, pre-registered win: **False**.
- The graph did NOT meet the pre-registered win criterion on this run; superiority is not claimed.
- Ablation (graph without traversal, retrieval only): evidence recall at budget 0.7775 (full evidence in context 0.7382) vs 0.8078 with depth-3 typed traversal: traversal contributes retrieval recall, and still trails vector recall on this split.
- Latency is retrieval+answer wall time measured under parallel evaluation load, not single-user latency.
- Config hash: `dbdc7cc07ae88044b4316ffa8bcdfd4904140ce10c2852dc030c3c9ee8b554ea`; prompt hash: `ba3d8feaea74e93d7b154ed7115a9a17ad115a9974aeef0c8b55e17fe969dec7`.
- Answer-process ledger: spent $0.0 of $15.0 cap; by purpose: `{}`. Extraction/embedding index costs are recorded in ingest summaries / provider ledger, not double-counted here.

## Cost and latency (index build)

- Ingest dev: 61/61 contracts ok, 0 failed, extraction cost $0.613651, avg entities 163.0, avg relations 215, avg SUPPORTED_BY links 88.0.
- Ingest test: 123/123 contracts ok, 0 failed, extraction cost $1.196973, avg entities 158.0, avg relations 210.2, avg SUPPORTED_BY links 88.1.
- Graph test total: index (extraction) $1.196973 + answers $1.207159 = $2.404132; amortised $0.001150 per question over 2091 questions.
- Vector test answers: $1.171485 ($0.000560 per question, answer only). The embedding index cost was not persisted into the finalised metrics artifact, so a vector amortised total is not claimed from artifacts.
- Costs are actual provider-reported per-call costs recorded in the ledger (OpenRouter `usage.cost`), under the $15 spend cap.

## Graph path examples

350 test predictions carry >=2 evidence spans and >=3 path edges. Three verified examples (distinct contracts; offsets from the candidate span inventory):

- Run `test1`, contract 228, hypothesis nda-2, label Contradiction, 24 path edges:
  - evidence `228:36` chars 1963-2275
  - evidence `228:34` chars 1752-1892
  - `Confidential Information` -[SUPPORTED_BY]-> `228 span 36`
  - `Advisory Council` -[SUPPORTED_BY]-> `228 span 36`
  - `HySafe` -[SUPPORTED_BY]-> `228 span 36`
  - `HySafe` -[PARTICIPANT]-> `Commissariat à l’Energie Atomique`
  - `NON DISCLOSURE AGREEMENT` -[DEFINES]-> `Confidential Information`
  - `HySafe` -[PARTICIPANT]-> `Risø National Laboratory`
  - `HySafe` -[PARTICIPANT]-> `Instituto Superior Technico`
  - `HySafe` -[PARTICIPANT]-> `TNO`
  - `HySafe` -[PARTICIPANT]-> `Universidad Politécnica de Madrid`
  - `HySafe` -[PARTICIPANT]-> `Building Research Establishment Ltd`
- Run `test1`, contract 41, hypothesis nda-2, label Contradiction, 22 path edges:
  - evidence `41:13` chars 1260-1472
  - evidence `41:14` chars 1472-1597
  - evidence `41:15` chars 1597-1729
  - evidence `41:16` chars 1729-1968
  - `State` -[SUPPORTED_BY]-> `41 span 14`
  - `State` -[SUPPORTED_BY]-> `41 span 16`
  - `Confidential Information` -[SUPPORTED_BY]-> `41 span 13`
  - `Contractor` -[SUPPORTED_BY]-> `41 span 14`
  - `State of Maryland` -[SUPPORTED_BY]-> `41 span 14`
  - `Non-Disclosure Agreement` -[DEFINES]-> `Confidential Information`
  - `Clause 7` -[BINDS]-> `State`
  - `Non-assignment Obligation` -[BINDS]-> `Contractor`
  - `Obligation to return Confidential Information` -[BINDS]-> `Contractor`
  - `Obligation to not disclose Confidential Information` -[BINDS]-> `Contractor`
- Run `test1`, contract 296, hypothesis nda-5, label Entailment, 22 path edges:
  - evidence `296:10` chars 1451-1868
  - evidence `296:13` chars 2159-2367
  - `Confidential Information` -[SUPPORTED_BY]-> `296 span 10`
  - `Receiving Party` -[SUPPORTED_BY]-> `296 span 10`
  - `party` -[SUPPORTED_BY]-> `296 span 10`
  - `Disclosing Party` -[SUPPORTED_BY]-> `296 span 10`
  - `party` -[SUPPORTED_BY]-> `296 span 13`
  - `Each party` -[SUPPORTED_BY]-> `296 span 13`
  - `Non-violation of Disclosing Party intellectual property` -[BINDS]-> `Receiving Party`
  - `Clause 6` -[DEFINES]-> `Confidential Information`
  - `Section 1` -[DEFINES]-> `Confidential Information`
  - `Restriction on dissemination` -[BINDS]-> `Receiving Party`

## Go to market (hypotheses, not validated demand)

- Buyer: in-house counsel, commercial lawyers, legal operations, and contract-review teams repeatedly reviewing NDAs.
- Costly workflow: finding cross-clause dependencies (definitions, exceptions, conditions, survival provisions) and verifying each conclusion against original wording.
- Value hypothesis: relationship-aware retrieval with inspectable evidence paths reduces navigation/verification time while keeping a human reviewer in control. Buying paths: per-seat, per-document, or API/embedded licensing for CLM platforms.
- Next validation: put the demo in front of practicing contract reviewers with their own NDAs; measure time-to-answer and evidence-checking effort vs current process. No customer interviews, revenue, or logos are claimed.

## Limitations

- NDA scope and the 17 ContractNLI hypotheses only; not legal advice, not a general contract platform.
- Graph extraction is LLM-based and can be wrong; provenance links facts to source text, but a reviewer must check the wording.
- One dataset, one configuration: even a measured win supports only the narrow pinned-split claim, not general graph-RAG superiority.
- Partial runs are labelled partial and never presented as full official results. Technical failures count as failed predictions, never rewritten as `NotMentioned`.
- Provider history: the direct Gemini key proved free-tier (429 at scale); the frozen run used OpenRouter serving the same Gemini models, actual per-call cost recorded.

## Rerun commands

```bash
make setup       # venv + pinned dependencies
make infra-up    # local HydraDB 0.5.0 node, waits for readyz
make smoke       # SelfGraph + HydraDB smoke
make test        # unit + leakage + evaluator tests
make eval-dev    # dev evaluation (resume-safe checkpoints)
make eval        # frozen official test evaluation
make eval-replay # recompute test metrics from predictions, no provider calls
make demo        # demo_data.json + static demo server
make report      # regenerate this report
```

Attribution: ContractNLI CC BY 4.0 (Koreeda & Manning, Findings of EMNLP 2021); SelfGraph Apache-2.0; HydraDB ELv2.
