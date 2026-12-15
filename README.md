# ClauseTrace

**Traceable contract reasoning.** ClauseTrace turns an NDA into a typed,
source-grounded knowledge graph, then answers questions about it with a
verdict, the exact source passages, and the relationship path that connects
them, so a reviewer can verify every conclusion against the original wording
in one click.

**Live ask-your-NDA (full stack, HydraDB + Nebius):**
https://clausetrace.64-177-224-185.sslip.io

**Static UI mirror (benchmark explorer + scorecard):**
https://clausetrace-two.vercel.app

Built for **Prove It: the HydraDB Hackathon**: build a real product on
SelfGraph, with an internal implementation strong enough to stand up against
vector RAG on a public benchmark. Industry: legal contract review.
Benchmark: ContractNLI.

> Status: product built and evaluated. The frozen configuration was run
> once on the official ContractNLI test split (run `test1`, 123 contracts,
> 2,091 examples, both arms complete, zero failed predictions). The graph
> arm did **not** meet the pre-registered win condition against vector RAG;
> the measured numbers and the honest reading are in
> [Benchmark proof](#benchmark-proof). Dev numbers are labelled dev.
> Live state: `artifacts/verification/STATUS.md`; full report:
> `artifacts/verification/final_report.md`.

## The problem

Contract review is not a passage-retrieval problem. A conclusion about an
obligation may depend on a definition in one section, an exception elsewhere,
a clause that qualifies the duty, and a termination provision that decides
whether it still applies. A vector retriever surfaces semantically similar
text; it does not represent or traverse the legal relationships between those
passages, and it cannot show its work.

A reviewer asking "Do confidentiality obligations survive termination?",
"Which parties are bound?", "What exceptions qualify this duty?", or "Is
disclosure to affiliates permitted?" needs the connected clauses, not the
single most similar paragraph, and needs to check every answer against the
original text.

## The product

For in-house counsel, legal operations, commercial lawyers and
contract-review teams who repeatedly review NDAs and commercial agreements.

**Workflow:** pick an NDA → ask a question → read the verdict with its proof
→ click any citation to see the exact span highlighted in the contract.

Each answer returns:

1. a conclusion: `Entailment`, `Contradiction`, or `NotMentioned`;
2. a short rationale grounded in the supplied evidence;
3. the exact source passages, quoted verbatim with span IDs and character
   offsets into the original text;
4. the typed graph path connecting them, e.g.
   `Obligation → HAS_EXCEPTION → Exception → SUPPORTED_BY → source span`;
5. an explicit **Needs human review** state when retrieval fails, provenance
   is missing, or model output cannot be validated. A technical failure is
   never disguised as `NotMentioned`, because "the system broke" and "the
   contract is silent" demand opposite responses.

ClauseTrace is decision support, not legal advice and not a substitute for
counsel. Extracted graph facts are treated as potentially wrong until
supported by source text, and no generated summary is ever cited as if it
were the original contract.

### Try it

```bash
make demo        # serve demo/ (static page + demo_data.json when generated)
# or directly:
cd demo && python3 -m http.server 8000   # http://127.0.0.1:8000/
```

The demo page explains the product, the workflow, the ontology and the
failure state, then lets you pick a real NDA and hypothesis, toggle between
the graph arm and the vector baseline, read the verdict and evidence, follow
the typed path, and click citations into the highlighted contract text.
Without `demo/demo_data.json` it renders a clearly labelled fictional sample;
sample content is never a benchmark result.

Product CLI (one question, one contract, full proof in the terminal):

```bash
PYTHONPATH=src .venv-sg/bin/python -m clausetrace.cli list --split dev
PYTHONPATH=src .venv-sg/bin/python -m clausetrace.cli ask \
  --split dev --contract 3 --hypothesis nda-19            # graph arm
PYTHONPATH=src .venv-sg/bin/python -m clausetrace.cli ask \
  --split dev --contract 3 --hypothesis nda-19 --arm vector
PYTHONPATH=src .venv-sg/bin/python -m clausetrace.cli ask \
  --split dev --contract 3 --hypothesis nda-19 --json
```

## How it works: the internal implementation

| Layer | Choice |
|---|---|
| Graph SDK | **SelfGraph 0.3.0**: text-to-graph extraction under a legal ontology schema, entity/relation store, search and traversal |
| Graph database | **HydraDB 0.5.0**: real persisted backend via SelfGraph's `HydraDBStore` (Bolt), one namespace per contract. No SQLite/Kuzu/Neo4j/in-memory substitute, and no silent fallback if HydraDB is down |
| Extraction + answer model | **Gemini 3.1 Flash-Lite** (`google/gemini-3.1-flash-lite` via OpenRouter), the same model for graph extraction and for answering in both arms |
| Vector baseline embeddings | `google/gemini-embedding-2` (768 dims, L2-normalized), via OpenRouter. Vector search exists only as the experimental comparator |
| Benchmark | **ContractNLI** official train/dev/test splits (607 NDAs, 17 fixed hypotheses) |
| Demo / CLI | Static page in `demo/`; `src/clausetrace/cli.py` |

Provider note, for honesty: the direct Gemini key available at sprint start
proved to be free-tier and rate-limited at benchmark scale, so calls route
through OpenRouter serving the same Gemini models. Actual per-call cost is
recorded from the provider response under a hard spend cap.

**Ontology.** Nodes: `Contract`, `SourceSpan`, `Clause`, `Party`,
`DefinedTerm`, `Obligation`, `Exception`, `Condition`, `Duration`,
`TerminationEvent`. Typed relations: `HAS_SPAN`, `SUPPORTED_BY`, `DEFINES`,
`CREATES_OBLIGATION`, `BINDS`, `QUALIFIED_BY`, `HAS_EXCEPTION`,
`CONDITIONED_ON`, `APPLIES_FOR`, `SURVIVES_AFTER`, `PERMITS`, `REFERENCES`.
Schema descriptions and synonyms steer extraction; off-schema output is
recorded as warnings, never silently trusted.

**Ingestion, per contract.** Deterministic facts first: the `Contract` node
and every candidate `SourceSpan` with exact character offsets and text,
linked by `HAS_SPAN` with quote-and-offset evidence. Then SelfGraph extracts
entities and relations from the contract text (entities and relations passes
only; preferences/decisions disabled) into the same HydraDB namespace. Then
the **provenance join**: every extracted entity is linked to the source spans
that mention it via `SUPPORTED_BY` edges carrying the exact quote and
offsets. Every fact an answer can use therefore traces to original text with
contract ID, span ID, offsets, exact text and contract hash.

**Question time, graph arm.** SelfGraph search seeds the graph with extracted
legal entities and source spans matching the question; typed traversal
expands across obligation/exception/condition/survival edges; candidate spans
are scored by seed strength and traversal distance, packed under a fixed
1,500-token context budget, and the answer model may cite only supplied span
IDs. Returned evidence is validated against the supplied set, and the
displayed path is assembled from relations actually persisted in HydraDB.
(Implementation detail, disclosed: traversal uses SelfGraph search plus
neighbour expansion over the persisted graph, measured roughly ten times
faster per query than SelfGraph's context-packing retrieve on this backend,
with the same subgraph.)

**Vector arm, for comparison.** The same candidate spans are embedded,
retrieved top-k by similarity within the same contract only, packed under
the identical budget, and answered by the identical model, prompt, output
schema and decoding settings. The only difference between arms is how
evidence is found.

## Benchmark proof

The benchmark exists to test the product claim, not to replace it.

**Research question.** On the official ContractNLI test split, does a
SelfGraph knowledge graph persisted in HydraDB improve contract reasoning and
evidence identification over a fair vector-RAG baseline with the same source
text, same answer LLM and equal retrieval-context budget? The graph is not
assumed to win.

**Dataset.** Canonical ContractNLI archive from Stanford
(<https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip>),
SHA-256 `e03fc77bbf8b53e2976a250e81d8a294bc3d5e5fb014521e477dee9340d6287b`,
audited in `artifacts/verification/02_dataset_audit.md`: train 423 documents /
7,191 examples, dev 61 / 1,037, test 123 / 2,091, 17 hypotheses, three labels
(`Entailment`, `Contradiction`, `NotMentioned`) with gold evidence spans.

**Leakage boundary.** Both arms receive only raw contract text, contract
ID/filename, and the candidate span inventory, identical for both arms and
provable per contract via ingestion fingerprints. Gold labels and gold
evidence selections are evaluator-only: they never enter indexing, graph
extraction, retrieval, prompts or tuning. The loader enforces this
structurally (`ContractInput` has no gold field; tests assert the field set).
All tuning happens on train/dev; configuration is frozen and hashed before
the single official test run.

**Fairness controls.** Same corpus, span inventory and exact span text, same
hypothesis wording, same answer model, prompt, output schema and decoding,
same context-token budget, retrieval restricted to the same contract, same
evaluator. Graph extraction cost and vector embedding/indexing cost are both
measured and reported separately, with amortized per-question cost.

**Metrics.** Classification accuracy, macro-F1, per-class precision/recall/F1;
evidence precision/recall/F1 against gold spans for
`Entailment`/`Contradiction` cases (`NotMentioned` counted separately);
retrieval evidence recall at budget; median/p95 latency; index-build, query
and amortized cost. Malformed output and provider failures count as failed
predictions, never rewritten as `NotMentioned`. A graph-without-traversal
ablation isolates whether typed traversal itself contributes.

**Pre-registered win condition:** graph evidence F1 at least **3 absolute
percentage points** above vector RAG on the official test split, with
classification macro-F1 no more than **1 point** worse, and cost/latency
trade-offs disclosed. If the graph does not meet it, the actual result is
reported and superiority is not claimed.

### Official test split: measured (frozen run `test1`)

Configuration was frozen after dev tuning (config hash
`dbdc7cc07ae88044b4316ffa8bcdfd4904140ce10c2852dc030c3c9ee8b554ea`, prompt
hash `ba3d8feaea74e93d7b154ed7115a9a17ad115a9974aeef0c8b55e17fe969dec7`,
dataset SHA-256 above) and run once on the official test split. No tuning
on test. Replay from saved predictions (`make eval-replay`) reproduces
accuracy, macro-F1 and evidence F1 exactly for both arms.

| Metric (official test, 123 contracts, 2,091 examples) | Vector RAG | ClauseTrace graph |
|---|---:|---:|
| Classification accuracy | 0.8283 | 0.8101 |
| Classification macro-F1 | 0.7797 | 0.7633 |
| Evidence precision | 0.8630 | 0.8469 |
| Evidence recall | 0.5923 | 0.5337 |
| Evidence F1 | 0.7025 | 0.6548 |
| Retrieval evidence recall in 1,500-token context | 0.9122 | 0.8078 |
| Full gold evidence inside context | 0.8788 | 0.7820 |
| Median / p95 query latency (parallel eval load) | 15.227s / 19.059s | 26.638s / 37.799s |
| Index-build cost | embedding cost not persisted in metrics artifact | $1.196973 extraction (123 contracts, 1,289 calls) |
| Answer cost (2,091 questions) | $1.171485 | $1.207159 |
| Amortized cost per question | $0.000560 answer-only | $0.001150 index + answers |

**Win check: NOT met.** Pre-registered criterion was graph evidence F1 at
least +3 points over vector with macro-F1 no more than 1 point worse.
Measured deltas: evidence F1 **-4.8 points** (0.6548 vs 0.7025), macro-F1
**-1.6 points** (0.7633 vs 0.7797). Superiority over vector RAG is not
claimed on this benchmark, this configuration, this split.

**What the graph did show.** Typed traversal contributes: removing it
(no-traversal ablation, retrieval only, same seeds and budget) drops
evidence recall in context from 0.8078 to 0.7775, so depth-3 traversal adds
**+3.0 points** of recall over seeds alone. Evidence precision is close to
vector (0.8469 vs 0.8630): when the graph cites, it cites about as
accurately; it surfaces fewer of the gold spans. 350 test predictions carry
at least two evidence spans and at least three persisted path edges; three
verified multi-span examples with span offsets are in
`artifacts/verification/final_report.md`. The product value that remains
measured, not asserted: every answer carries verbatim evidence with offsets
and the typed relationship path, which the vector arm cannot produce.

**Reading, honestly.** On ContractNLI, where hypotheses are fixed and
evidence is usually localised, dense retrieval over candidate spans is a
strong baseline and this graph configuration's retrieval recall (0.8078)
trails it (0.9122) by about 10 points. That recall gap, not citation
precision, drives the evidence-F1 loss. Closing it is future work
(extraction quality, seed scoring, traversal policy), to be tuned on
dev/train only and re-frozen before any new test claim.

### Development split (tuning split, labelled dev)

| Dev split (61 contracts, 1,037 examples) | Vector RAG | ClauseTrace graph |
|---|---:|---:|
| Classification accuracy | 0.8187 | 0.7927 |
| Classification macro-F1 | 0.7597 | 0.7489 |
| Evidence precision / recall / F1 | 0.8440 / 0.6124 / 0.7098 | 0.8396 / 0.5285 / 0.6487 |
| Evidence recall inside 1,500-token context | 0.8998 | 0.7622 |
| Evidence recall, graph without traversal (ablation) | n/a | 0.7435 |

Dev tuning (hybrid entity-plus-span seeding, depth-3 traversal) lifted graph
retrieval recall from 0.576 to 0.762 before the freeze; the same ordering
held on test. Dev is not the official result.

## How to run

```bash
make setup       # create venv, install pinned dependencies (SelfGraph 0.3.0, ...)
make infra-up    # start local HydraDB 0.5.0 node (Bolt 127.0.0.1:7687)
make smoke       # SelfGraph + HydraDB ingest/retrieve smoke on one dev contract
make test        # unit + leakage + evaluator tests
make eval-dev    # development-split evaluation, both arms (tuning loop)
make eval        # frozen official ContractNLI test evaluation, both arms
make eval-replay # recompute metrics from saved predictions, no provider calls
make demo        # generate demo_data.json from run artifacts, serve demo/
make report      # regenerate artifacts/verification/final_report.md
```

Evaluation is checkpointed per prediction and resume-safe; retrieval and
ingestion are cached per split. Check `artifacts/verification/STATUS.md` for
which stages have actually run.

## Go to market

- **Buyer:** in-house counsel, legal operations, commercial lawyers and
  contract-review teams that repeatedly review NDAs and commercial agreements.
- **Costly workflow:** finding cross-clause dependencies, definitions,
  exceptions, conditions and survival provisions scattered across a document,
  then verifying each conclusion against the original wording.
- **Value hypothesis:** relationship-aware retrieval with inspectable
  evidence paths reduces navigation and verification time per contract while
  keeping a human reviewer in control. Possible buying paths: per-seat
  subscription for legal teams, per-document review, or API/embedded
  licensing for contract lifecycle management platforms.
- **Next validation step:** put the demo in front of a small number of
  practicing contract reviewers with their own NDAs and measure time-to-answer
  and evidence-checking effort against their current process.

These are hypotheses to validate, not established customer demand. No
customer interviews, willingness-to-pay evidence, revenue or logos are
claimed.

## Limitations

- Initial scope is NDAs and the 17 ContractNLI hypotheses; this is not a
  general contract platform. Arbitrary formats, jurisdictions, OCR/PDF
  parsing, multi-document due diligence, accounts and payments are out of
  scope for the MVP.
- Graph extraction is LLM-based and can be wrong; provenance links every fact
  back to source text, but a reviewer must still check the wording. On dev,
  graph retrieval recall currently trails vector recall (table above).
- The benchmark measures one dataset and one configuration. Even a measured
  win would support only the narrow claim: on the pinned ContractNLI test
  split, this configuration achieved X versus Y under the stated protocol,
  not "graph RAG is always better" or "lawyer-grade".
- Cost and latency trade-offs of graph extraction versus embedding are part
  of the result and will be disclosed, including if unfavourable.

## Licenses and attribution

- **ContractNLI** dataset: CC BY 4.0, subject to the dataset's stated terms.
  Cite: Yuta Koreeda and Christopher D. Manning, *ContractNLI: A Dataset for
  Document-level Natural Language Inference for Contracts*, Findings of
  EMNLP 2021. <https://aclanthology.org/2021.findings-emnlp.164/>
- **SelfGraph**: Apache License 2.0. <https://github.com/hydra-db/selfgraph>
- **HydraDB**: Elastic License 2.0 (ELv2). <https://github.com/hydra-db/hydradb>
