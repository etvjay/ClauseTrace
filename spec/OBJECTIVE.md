# OBJECTIVE.md — Research Objective and Benchmark Protocol

## 1. Primary research question

**On the official ContractNLI test split, does a SelfGraph knowledge graph persisted in HydraDB improve document-level contract reasoning and evidence identification over a fair vector-RAG baseline when both systems use the same source text, the same answer LLM, and an equal retrieval-context budget?**

The project must answer this with measured results. The graph is not assumed to win.

## 2. Benchmark choice

**Benchmark:** ContractNLI — <https://stanfordnlp.github.io/contract-nli/>  
**Canonical archive:** <https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip>  
**Paper:** Koreeda and Manning, *ContractNLI: A Dataset for Document-level Natural Language Inference for Contracts*, Findings of EMNLP 2021, <https://aclanthology.org/2021.findings-emnlp.164/>.

The benchmark page documents:

- 607 non-disclosure agreements;
- 17 fixed legal hypotheses;
- three-way NLI labels: `Entailment`, `Contradiction`, `NotMentioned`;
- evidence spans represented as sentence/list-item spans with character offsets;
- JSON data with separate document text, span inventory, and gold annotation records;
- a CC BY 4.0 release, subject to the dataset's stated terms.

### Dataset audit is a required first gate

Do not assume archive filenames, split counts, JSON structure, or mirror equivalence. Download the canonical Stanford archive, inspect it, and write a machine-readable dataset manifest containing:

- canonical source URL;
- archive SHA-256;
- exact file names and official split names;
- document count by split;
- hypothesis count and IDs;
- labelled example count by split;
- label distribution by split;
- validation errors and duplicate IDs;
- dataset license/attribution notice.

The official test split is mandatory for final claims. Do not substitute a random split or a third-party mirror's split. If the canonical archive does not expose the expected official test split, stop and report the blocker rather than inventing one.

## 3. Leakage boundary

The system under test may use the raw text of each contract and the non-label metadata needed to identify and segment that document.

For both systems, the following are permitted as non-label input:

- raw `document.text`;
- contract/document ID and filename;
- the benchmark-provided candidate `document.spans` inventory (sentence/list-item text boundaries and character offsets), provided the exact same inventory is used for both systems.

The following are strictly evaluator-only and must never enter indexing, graph extraction, retrieval, prompt construction, entity resolution, schema tuning, or answer generation:

- gold `choice` values;
- gold evidence span ID selections inside `annotation_sets[*].annotations`;
- any label-derived statistics used to choose a retrieval result or prompt;
- any post-hoc test-set error analysis used to modify the final configuration.

The `document.spans` inventory provides the candidate source units. The annotation's selected span IDs are the gold answer. Do not confuse these two fields.

Add automated tests proving that index-building functions accept text/metadata only and cannot receive the gold annotation object. Add a test that the graph and vector systems receive byte-identical source text and identical candidate span IDs for a given contract.

## 4. Systems to compare

### System A — vector RAG baseline

- Index the candidate source spans from each contract using one pinned embedding model.
- Search only within the selected contract; no cross-contract leakage.
- Retrieve top-k spans by vector similarity to the hypothesis.
- Pack context up to the shared token budget.
- Use the shared answer prompt, shared answer LLM, and shared decoding parameters.
- Return the three-way label and selected source span IDs.

### System B — ClauseTrace graph route

- Ingest exactly the same contract text and candidate source spans through SelfGraph.
- Persist the graph in HydraDB using SelfGraph's `HydraDBStore` integration.
- Use a pinned ontology/schema and SelfGraph's supported text-to-graph extraction path.
- Retrieve question-relevant seeds and perform bounded, typed graph traversal to gather related clauses, obligations, definitions, parties, exceptions, conditions, and source spans.
- Pack context up to the same token budget as System A.
- Use the exact same answer prompt, answer LLM, decoding parameters, and output schema.
- Return the three-way label, selected source span IDs, and a verifiable graph path for every graph-derived explanation.

### Required graph ablation — graph without relationship traversal

Where feasible, add System C: SelfGraph's graph seeds/source spans without multi-hop relationship expansion. This tests whether typed graph traversal contributes beyond merely extracting or indexing text. Record it as an ablation, not as the primary baseline.

## 5. Fairness controls

The vector and graph arms must share:

| Control | Required equality |
|---|---|
| Corpus | Same official split and contract text |
| Source units | Same span inventory and exact text |
| Query | Exact same hypothesis wording |
| Answer model | Same provider and exact model ID/version |
| Answer prompt | Same template and output schema |
| Decoding | Same temperature, top-p, max output tokens, and seed where supported |
| Context budget | Same tokenizer and maximum retrieved-context token budget |
| Scope | Retrieval filtered to the same contract only |
| Execution | Same hardware/process environment and equivalent concurrency |
| Evaluation | Same gold records and evaluator implementation |

The graph arm may use LLM calls to extract facts and relations during indexing. That is part of the method and must be measured. The vector arm may incur embedding/indexing cost. Record both preprocessing/indexing costs separately and amortize them transparently.

Pin and report the answer LLM model identifier. If SelfGraph extraction uses a different model, state that as a protocol deviation. Prefer the same configured LLM for graph extraction and answer generation when the provider and SelfGraph integration support it. Never claim strict same-LLM parity if it was not achieved.

## 6. Metrics

### Primary task metrics

1. **Classification macro-F1** across `Entailment`, `Contradiction`, and `NotMentioned`.
2. **Classification accuracy**.
3. **Per-class precision, recall, and F1** to expose class imbalance.

### Evidence metrics

4. Evidence precision, recall, and F1 against ContractNLI's gold evidence spans for `Entailment` and `Contradiction` cases.
5. Evidence metrics must exclude `NotMentioned` cases from the positive evidence calculation, while reporting their count and verifying predicted evidence is empty.
6. Use the benchmark's source-span IDs as the evidence unit. Predictions must reference only source-span IDs actually made available to that system. Define and test the exact mapping before running the test set.

### Operational metrics

7. Retrieval latency and end-to-end query latency: median and p95.
8. Index/build time and index-time cost per contract.
9. Query-time input/output tokens and estimated/provider-reported cost.
10. Amortized cost per question at query volumes of 1, 17, 100, and 1,000 questions per contract (or report the closest supportable values and formulas).
11. Index size / node and edge counts, plus any graph traversal work counters available.

### Cost accounting

Report at least three separate quantities:

- **Index-build cost:** graph extraction/model calls for SelfGraph; embedding calls for vector RAG; CPU/storage time where measured.
- **Query-time cost:** answer-model calls, retrieval compute, tokens, and provider-reported or calculated inference cost.
- **Amortized cost per question:** `(index-build cost / assumed questions per contract) + query-time cost`.

Do not omit graph extraction costs. Do not compare graph query-time cost alone against vector total cost. If exact provider cost is unavailable, report tokens and a documented pricing estimate with its source/date; label estimates as estimates.

## 7. Test-set discipline

- Use train/dev only for design choices, schema iteration, chunking, prompt revisions, and retrieval hyperparameters.
- Do not select the best configuration by looking at official test labels or scores.
- Before final test evaluation, freeze and hash code commit, configuration, prompt, schema, model IDs, and dataset archive.
- Run the official test split once for the frozen configuration. A rerun is allowed only to repair a documented infrastructure/evaluator failure without changing model, prompt, retrieval settings, or code that affects predictions.
- If any test-driven changes are made, the reported run is exploratory and must not be described as a clean held-out result. Do not claim test-set independence after such changes.

`make eval-dev` is the iteration command. `make eval` is the frozen official test command and must reproduce the reported test metrics from the pinned run configuration.

## 8. Reproducibility artifacts

Each evaluation run must write a self-contained directory such as:

```text
artifacts/eval/<run_id>/
  manifest.json
  dataset_manifest.json
  config.json
  environment.json
  predictions.vector.jsonl
  predictions.graph.jsonl
  predictions.graph_no_traversal.jsonl   # when implemented
  metrics.json
  cost.json
  latency.json
  report.md
  checksums.sha256
```

Each prediction row should include:

- split, contract ID, hypothesis ID/text;
- predicted and gold label (gold only in evaluator output, never in inference logs/prompts);
- predicted and gold evidence span IDs;
- retrieved source span IDs;
- graph path node/edge IDs for graph results;
- input/output token counts;
- retrieval, model, and end-to-end timing;
- model/provider identifiers and errors.

Protect raw secrets. Store only redacted provider metadata. Do not write API keys, auth headers, or environment dumps containing secrets into artifacts.

## 9. Required benchmark report

The report must state:

- exact official split and sample count;
- archive checksum and source;
- model and embedding model IDs;
- SelfGraph and HydraDB versions;
- prompt/schema/config hashes;
- fairness controls and any deviations;
- vector versus graph classification and evidence metrics;
- latency and cost breakdown;
- confidence intervals or bootstrap intervals where feasible;
- a failure analysis, including examples where graph traversal helped and where it hurt;
- whether the graph actually beat the vector baseline.

Do not claim a win unless the measured data supports it.

## 10. Minimum graph-specific proof

A graph must do demonstrable work. The report/demo must show at least three real examples where:

1. the graph system retrieved a relationship path connecting more than one source span;
2. each edge on that path exists in HydraDB and has provenance;
3. the linked spans contribute to the answer or evidence selection;
4. the same path was not simply hard-coded for the benchmark hypothesis;
5. the app can open the original source text for each cited span.

Also report an ablation or other evidence that relationship traversal—not just extra context, prompt differences, or extra LLM calls—contributed to any observed gain.

## 11. Claim policy

Allowed: “On the pinned ContractNLI test split, this configuration achieved X versus Y under the stated protocol.”

Not allowed without evidence: “GraphRAG is always more accurate,” “ClauseTrace understands contracts,” “lawyer-grade,” or “eliminates legal review.”

A negative result is still a valid experiment. It is not a winning submission, but it must be reported honestly.
