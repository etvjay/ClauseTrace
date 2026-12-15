# PRODUCT.md — ClauseTrace

**Product name:** ClauseTrace  
**Category:** Legal document intelligence / contract review decision support  
**Initial document type:** Non-disclosure agreements (NDAs)  
**Primary user:** In-house counsel, commercial lawyers, legal operations, and contract-review teams  
**Core stack:** SelfGraph + HydraDB + one configured LLM; vector retrieval exists only as the experimental baseline.

## 1. Product thesis

Contract review is not simply a passage-retrieval problem. A conclusion about an obligation may depend on a definition in one section, an exception elsewhere, a clause that qualifies the obligation, and a termination provision that changes whether it continues to apply.

A vector retriever can surface semantically similar text. It does not inherently represent or traverse the legal relationships between those passages.

**ClauseTrace turns an NDA into a source-grounded, queryable graph of contract meaning.** A reviewer asks a question and receives:

1. a benchmark-compatible conclusion;
2. the exact source passages supporting the conclusion;
3. the relationship path connecting those passages;
4. an explicit indication when the available graph does not support a conclusion.

The product promise is **traceable contract reasoning**, not autonomous legal advice.

## 2. Initial user problem

A reviewer needs to answer questions such as:

- Do confidentiality obligations survive termination?
- Which parties are bound by a particular obligation?
- What exceptions qualify the recipient's confidentiality obligations?
- Is disclosure to affiliates or advisers permitted?
- What does the agreement require when confidential information is returned or destroyed?
- Which definition changes the scope of a clause?

The difficult cases are those where the answer is distributed across several clauses. Returning one highly similar paragraph is not enough.

## 3. MVP workflow

### A. Select a contract

The demo opens with a small, real subset of the ContractNLI NDA corpus. The reviewer selects a contract and sees its source text and document identifier. Do not imply that the application has processed an entire external legal repository.

### B. Ask a question

The reviewer selects one of the benchmark hypotheses or enters a natural-language question. The benchmark path must preserve the original ContractNLI hypothesis text exactly.

### C. Retrieve connected evidence

SelfGraph extracts and stores entities and relations in HydraDB. At question time, ClauseTrace uses SelfGraph retrieval and bounded graph expansion to collect relevant source spans and the relationships connecting them.

### D. Return a review result

For benchmark questions, the result uses exactly one of:

- `Entailment`
- `Contradiction`
- `NotMentioned`

The product UI may additionally show a non-benchmark operational state such as `Needs human review` when retrieval fails, a model call fails, or the evidence is insufficient. Never silently map a technical failure to `NotMentioned`.

### E. Inspect the evidence path

The reviewer can open every cited source span in the original text and inspect the graph path, for example:

`Agreement → Clause → Obligation → Exception → Source span`

The path is an explanation of retrieved relationships, not a substitute for the original contractual wording. Each relation and evidence item must preserve source provenance.

## 4. Core screens

Keep the interface to one polished workspace rather than a broad legal platform.

### Contract workspace

- contract selector and document metadata;
- question/hypothesis selector;
- answer label and concise explanation;
- evidence list with exact quotes and clause/span references;
- graph view showing relevant nodes and typed edges;
- retrieval and model status, so failures are visible.

### Evaluation page

- baseline versus graph scorecard;
- classification accuracy and macro-F1;
- evidence precision, recall, and F1;
- median and p95 query latency;
- measured cost per question and index-build cost;
- run ID, commit hash, model ID, dataset checksum, and configuration fingerprint.

Do not spend time building authentication, billing, multi-tenant controls, document management, or a general legal workflow engine for the hackathon MVP.

## 5. Graph model

Use SelfGraph's schema/ontology features and HydraDB persistence. The following is a conceptual domain model; adapt it to the exact APIs and schema constraints of the pinned SelfGraph release.

### Node types

| Node | Meaning | Required provenance |
|---|---|---|
| `Contract` | One NDA | contract ID, filename, SHA-256 |
| `SourceSpan` | A sentence/list item from the dataset's span inventory | span ID, start/end offsets, exact text, contract ID |
| `Clause` | A legal clause or section concept | source span IDs, extraction metadata |
| `Party` | Disclosing party, receiving party, affiliate, adviser, etc. | supporting source span IDs |
| `DefinedTerm` | A capitalized or expressly defined term | definition span IDs |
| `Obligation` | A duty imposed by the contract | source span IDs and obligated party |
| `Exception` | A carve-out or limitation | source span IDs |
| `Condition` | A trigger or condition attached to an obligation | source span IDs |
| `Duration` | A time period or survival period | source span IDs |
| `TerminationEvent` | Termination or expiry concept | source span IDs |

### Relationship types

| Relationship | Intended meaning |
|---|---|
| `HAS_SPAN` | Contract contains a source span |
| `SUPPORTED_BY` | Extracted fact/clause is grounded in a source span |
| `DEFINES` | A clause defines a term |
| `CREATES_OBLIGATION` | A clause creates an obligation |
| `BINDS` | An obligation applies to a party |
| `QUALIFIED_BY` | A provision is limited or qualified by another provision |
| `HAS_EXCEPTION` | An obligation has an exception |
| `CONDITIONED_ON` | An obligation depends on a condition |
| `APPLIES_FOR` | An obligation has a duration |
| `SURVIVES_AFTER` | An obligation continues after a termination/expiry event |
| `REFERENCES` | A clause refers to a defined term or another provision |

Only create a relation when the source text supports it. Do not manufacture `CONFLICTS_WITH`, `SUPERSEDES`, or other legal conclusions merely because two passages mention similar topics. Such relations require explicit evidence and an auditable extraction rule.

### Provenance contract

Every fact used in an answer must be traceable to at least one source span. Preserve, where available:

- `dataset_split` and `contract_id`;
- `source_span_id`;
- exact character start/end offsets in the original document;
- exact source text;
- SHA-256 of the original contract text;
- extractor/provider/model and extraction timestamp;
- ontology/schema version;
- SelfGraph fact/entity/relation identifiers;
- graph path edge identifiers.

Do not cite a generated summary as if it were the original contract. The UI must quote the original span.

## 6. Retrieval and answer contract

### Graph route

1. Receive a contract ID and question/hypothesis.
2. Run SelfGraph retrieval against that contract's graph.
3. Use the installed SelfGraph-supported APIs to expand relevant seed nodes across a bounded set of typed edges.
4. Collect connected `SourceSpan` nodes and original source text.
5. Construct a path/evidence bundle under the same context-token budget as the vector baseline.
6. Ask the shared answer model to classify and select evidence from only the supplied candidate span IDs.
7. Validate that returned evidence IDs were actually supplied and that every displayed path edge exists in HydraDB.

### Vector baseline route

1. Use the exact same contract source text and source-span inventory.
2. Embed the same source-span text with a pinned embedding model.
3. Retrieve top-k spans by similarity, filtered to the same contract ID.
4. Apply the same context-token budget.
5. Use the same answer model, response schema, and decoding parameters as the graph route.

### Answer schema

Use structured output equivalent to:

```json
{
  "label": "Entailment | Contradiction | NotMentioned",
  "rationale": "Short explanation grounded in the supplied evidence.",
  "evidence_span_ids": ["contract-id:span-001"],
  "limitations": []
}
```

The actual parser must reject unknown labels, malformed output, unknown span IDs, unsupported citations, and evidence not present in the supplied context. For `NotMentioned`, the expected evidence list is empty. A technical failure is a failed prediction, not a convenient `NotMentioned` label.

## 7. Product guardrails

- ClauseTrace is decision support, not legal advice or a substitute for counsel.
- No statement may be presented as an obligation unless the original source text is available.
- No conclusion without accessible evidence; show `Needs human review` when provenance is missing or contradictory.
- Do not invent page numbers, clause numbers, parties, dates, or source text.
- Preserve original wording and offsets; do not silently normalize the text used for citations.
- Treat extracted graph facts as potentially wrong until supported by source text.
- Do not train or tune on the official test annotations.
- Never display benchmark labels as if they were the system's own prediction.

## 8. Target buyer and commercial hypothesis

**Initial buyer:** legal teams that repeatedly review NDAs and commercial agreements.

**Pain hypothesis:** legal reviewers spend time finding cross-clause dependencies, exceptions, definitions, and survival provisions; a system that reduces navigation time while preserving reviewable evidence may be valuable.

**Potential buying paths:** per-seat subscription for legal teams, per-document review, or API/embedded licensing for contract lifecycle management platforms.

These are hypotheses to validate, not established customer demand. Do not invent customer interviews, willingness-to-pay evidence, revenue, or customer logos. A strong hackathon GTM section should state the buyer, expensive workflow, measurable value, and the next validation experiment.

## 9. MVP scope

### Must ship

- real SelfGraph + HydraDB integration;
- ContractNLI official dataset loader and split validation;
- one vector RAG baseline;
- graph retrieval and evidence paths;
- shared LLM answer layer;
- reproducible evaluation and cost/latency report;
- simple demo UI or a polished CLI if UI time is insufficient;
- setup and demo instructions.

### Explicitly out of scope

- legal advice or autonomous contract negotiation;
- support for every contract format and jurisdiction;
- arbitrary multi-document due diligence;
- user accounts, teams, payments, and production security;
- generalized OCR/PDF parsing where the benchmark JSON already supplies text;
- unverified claims that graph reasoning is better before evaluation.

## 10. Definition of product success

A lawyer can select an NDA, ask a supported question, see a correct-or-qualified conclusion, inspect the actual source text, and follow the graph path that connected the evidence. Separately, the benchmark report shows whether this graph route improves on a fair vector RAG baseline.
