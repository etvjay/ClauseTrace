# SelfGraph API probe (verified against installed package)

Date: 2026-12-14 ~21:47 WAT. Probe-only: package installed + source/docstring inspection +
offline construction/validation. No paid LLM calls, no backend writes in this lane.
Nothing here is product evidence; it is the API contract for the main lane to code against.

## Pinned versions (venv: `~/workspace/clausetrace/.venv-sg`, Python 3.12.3)

```
selfgraph==0.3.0        # pip install "selfgraph[llm]"  (PyPI latest, 2026-12-07)
litellm==1.113.4        # [llm] extra
instructor==1.18.0      # [llm] extra
neo4j==6.4.1            # Bolt driver, core dep
pydantic==2.14.4
tiktoken==0.14.0        # pulled by litellm; used by chunker when present
openai==3.69.0          # pulled by instructor/litellm
```

Core deps are only `neo4j>=5.14` + `pydantic>=2.11`. The `[llm]` extra adds
`instructor` + `litellm` (which drags in boto3/huggingface-hub etc.; install took ~4 min).
Pin `selfgraph[llm]==0.3.0` in project deps.

NOTE: PyPI 0.3.0 is behind GitHub main. In 0.3.0 there is **no `SQLiteStore`** (stores are
`HydraDBStore`, `Neo4jStore`, `CypherStore`, `KuzuStore`, `FalkorDBStore`, all lazy-imported
from `selfgraph`). Code against 0.3.0 signatures below, not the GitHub README.

## Constructor

```python
SelfGraph(
    store: GraphStore,                       # positional, required
    *,
    llm=None,                # LLMConfig | dict | "provider/model" str | object with async generate(system=, user=, output=)
    llm_tasks=None,          # per-task switches, see below
    instructions=None,       # ExtractionInstructions | dict {entities, relations, preferences, decisions: str}
    prompts=None,            # ExtractionPrompts | dict of PromptTemplate {system, user, version}
    extractor=None,          # custom Extractor; overrides LLM extraction
    namespace="default",     # logical partition inside the store; non-empty, no edge whitespace
    schema=None,             # Schema | dict (see Ontology)
    schema_mode="warn",      # "off" | "warn" | "strict"  (strict/warn need a schema)
    resolver=None,           # "exact" | "default" | "fuzzy" | "llm" | EntityResolver
    contradiction=None,      # "off" | "warn" | "supersede" | "llm"
    level="balanced",        # "light" | "balanced" | "max"
    max_tier="max",          # cost ceiling preset
    extraction=None,         # "regex" | "spacy" | "llm"
    seeds=None,              # "bm25" | "synonyms" | "embeddings"
    embedder=None, rerank=None, reranker=None, provider=None,
)
SyncSelfGraph(store, **same_kwargs)   # sync mirror: same methods without await;
                                      # .insert/.entities/.relations proxied; use for CLI/scripts
```

Lifecycle: `async with SelfGraph(...) as graph:` initializes (store constraints/indexes +
HydraDB version check) and closes. Or `await graph.initialize()` / `await graph.close()`.
First use auto-initializes if you skip it. `graph.tiers -> dict`, `graph.schema -> Schema|None`,
`graph.namespace`, `graph.store`. Also `SelfGraph.connect(store="hydradb", uri=..., auth=..., llm_provider=..., llm_model=..., namespace=...)`
and `SelfGraph.from_env()` (SELFGRAPH_* env vars) exist; explicit construction is clearer.

### Levels / tiers (verified in `tiers.py`)

| capability | light | balanced (default) | max |
|---|---|---|---|
| extraction | regex | spacy (else regex) | llm |
| resolution | exact | default | llm |
| contradiction | warn | warn | llm |
| seeds | bm25 | synonyms | embeddings |
| traversal | bfs | bfs | ppr |
| rerank | off | off | embeddings |

Key behaviour: **passing `llm=` turns extraction to `llm` even at `level="balanced"`**
(verified: tiers = extraction llm, resolution default, contradiction warn, seeds synonyms,
traversal bfs, rerank off). That is the cheap correct config for ClauseTrace: LLM extraction,
no embedding seeds, no LLM resolution/contradiction. Do NOT use `level="max"` (adds LLM
resolution + contradiction + embedding seeds/rerank = extra paid calls, and needs an embedder).
`level="max"` without an LLM raises. `max_tier="balanced"` caps every capability at balanced
ceilings (extraction ceiling spacy, so it would also cap LLM extraction: avoid).

## HydraDBStore

```python
HydraDBStore(uri: str, *, auth: str | tuple[str, str] | None = None,
             database: str | None = None, **driver_kwargs)
```

- `uri` must be a Bolt URI: `"bolt://127.0.0.1:7687"` (schemes bolt/neo4j variants accepted;
  non-Bolt raises StoreError). No userinfo in URI (must be percent-encoded if present; just use auth).
- `auth`: `(user, password)` tuple, or `"user:password"`, or a **bare token string**
  (user defaults to `"neo4j"`, token is the password). HydraDB local node: any non-empty user,
  password = the auth-token file contents. So `auth=("neo4j", token)` or `auth=token`.
- `database` defaults to `"default"` (HydraDB graph id). Leave unset unless node configured otherwise.
- `driver_kwargs` pass to neo4j AsyncGraphDatabase.driver; connection timeouts default 10s.
- Constructor does **not** connect (driver is lazy). Connection + version check happen on
  `initialize()`/first use: server must report `SlateDBGraph/<version>` >= **0.5.0**
  (prerelease of 0.5.0 rejected). Auth failure with no auth set gives a specific
  `store_auth_failed` hint; wrong engine (Neo4j/Memgraph) gives `wrong_engine`.
- Writes are **auto-commit/incremental, not atomic**: `insert.facts` docstring states a
  mid-batch failure on HydraDB can leave earlier writes in place; re-running the same facts
  is idempotent upsert and reconciles. Design ingest to be re-runnable per contract.
- One node/edge row must fit a 2 MiB Bolt message (write cap ~1.94 MiB). A SourceSpan entity
  with full span text in properties is fine; do not put a whole contract text in one property.
- Namespace partitions one store: use one namespace per contract
  (e.g. `namespace=f"contract-{contract_id}"`) for clean per-contract retrieval isolation,
  or one namespace per split + contract-scoped entity ids. Per-contract namespace is the
  simplest leakage/isolation story; verify namespace count is fine at 123+61 scale on HydraDB.

## LLMConfig / providers

```python
LLMConfig(*, provider: str, model: str, api_key=None, base_url=None,
          temperature=0.0, max_retries=3, timeout=120.0, concurrency=4)
```

Routing is litellm + instructor. The litellm model id is built as `f"{provider}/{model}"`
unless model already starts with `provider/`. Structured output via instructor:
`Mode.TOOLS` generally, `Mode.JSON` for gemini/vertex_ai. Temperature is not sent to Gemini
models. `api_key=None` falls back to the provider env var (e.g. GEMINI_API_KEY/GOOGLE_API_KEY).

- **Gemini (chosen lane)**: `LLMConfig(provider="gemini", model="gemini-3.1-flash-lite", api_key=...)`
  validates offline. Extraction uses JSON mode, which is the reliable path for Gemini.
- **OpenAI-compatible (Nebius Token Factory etc.)**: use `provider="openai"` +
  `base_url="https://api.tokenfactory.nebius.com/v1/"` + `model="<vendor/model>"`.
  Verified offline that this validates (model prefix conflict check is skipped when base_url
  is set, and provider validation is skipped when base_url is set). Litellm then calls
  `openai/<vendor/model>` against `api_base`, which is the standard OpenAI-compatible route.
  Do NOT invent `provider="nebius"`: it validates only because base_url skips the check, but
  litellm would receive `nebius/<model>` and fail to route.
- Known first-party providers without base_url: anthropic, openai, gemini, google, mistral,
  xai, deepseek, cohere, perplexity (+ azure, bedrock, cerebras, fireworks_ai, groq, ollama,
  openrouter, together_ai, vertex_ai, ...). Unknown provider without base_url raises at
  LLMConfig construction with a did-you-mean hint.
- Shorthand: `llm="gemini/gemini-3.1-flash-lite"` also works (no api_key/base_url control).
- Custom client escape hatch: any object with `async generate(system=, user=, output=<pydantic type>)`
  and optional `concurrency`/`base_url` attrs can be passed as `llm=`. Useful if we need
  token/cost accounting wrapped around every extraction call: wrap, count, delegate.
  **Cost accounting note:** SelfGraph does not surface token usage in InsertResult.
  For cost reporting, wrap the LLM client (or count calls x chunk tokens) ourselves.

### Extraction call count (critical for cost/time)

`insert.text` chunks at **512 tokens** (tiktoken if present, else ~4 chars/token; overlap 64)
and runs **one LLM call per chunk per enabled pass**. Passes: entities, relations,
preferences, decisions. Default with `llm=` = all 4 passes enabled.
**Disable preferences + decisions** (useless for contracts, halves extraction cost):

```python
llm_tasks={"preferences": {"enabled": False}, "decisions": {"enabled": False}}
# llm_tasks keys: entities, relations, preferences, decisions, resolution, contradiction, seeds, rerank
# each: {"enabled": bool, "model": LLMArg | None}
```

Estimate: avg test contract ~11,218 chars ~2,800 tokens -> ~6 chunks -> ~12 extraction calls
per contract with 2 passes (vs 24 with 4). Dev+test = 184 contracts -> ~2,200 extraction calls.
Concurrency: `LLMConfig(concurrency=N)` gates chunk parallelism (default 4, semaphore is
concurrency x passes). Raise carefully against Gemini rate limits.
Partial failure: a failed chunk/pass becomes an `extraction_partial_failure` warning in
InsertResult and the rest still lands; whole-input failure raises ExtractionError.
Check `result.warnings` after every insert; do not assume completeness.

## Ontology / Schema format

Plain dict accepted anywhere `schema=` is taken. Verified parse:

```python
schema = {
  "name": "clausetrace-nda", "version": "1",
  "entities": [
    {"name": "Contract", "description": "...", "synonyms": ["agreement", "nda"],
     "aliases": [], "properties": [{"name": "sha256", "type": "string", "required": False}]},
    {"name": "SourceSpan", "synonyms": ["clause text", "passage"]},
    {"name": "Clause"}, {"name": "Party", "synonyms": ["disclosing party", "receiving party"]},
    {"name": "DefinedTerm"}, {"name": "Obligation"}, {"name": "Exception"},
    {"name": "Condition"}, {"name": "Duration"}, {"name": "TerminationEvent"},
  ],
  "relations": [
    {"type": "HAS_SPAN", "from": {"types": ["Contract"]}, "to": {"types": ["SourceSpan"]}},
    {"type": "SUPPORTED_BY", "from": {"types": ["Clause", "Obligation", "Exception"]},
     "to": {"types": ["SourceSpan"]}},
    {"type": "DEFINES", "from": {"types": ["Clause"]}, "to": {"types": ["DefinedTerm"]}},
    {"type": "CREATES_OBLIGATION", "from": {"types": ["Clause"]}, "to": {"types": ["Obligation"]}},
    {"type": "BINDS", "from": {"types": ["Obligation"]}, "to": {"types": ["Party"]}},
    {"type": "QUALIFIED_BY", "from": {"types": ["Obligation", "Clause"]},
     "to": {"types": ["Clause", "Exception", "Condition"]}},
    {"type": "HAS_EXCEPTION", "from": {"types": ["Obligation"]}, "to": {"types": ["Exception"]}},
    {"type": "CONDITIONED_ON", "from": {"types": ["Obligation"]}, "to": {"types": ["Condition"]}},
    {"type": "APPLIES_FOR", "from": {"types": ["Obligation"]}, "to": {"types": ["Duration"]}},
    {"type": "SURVIVES_AFTER", "from": {"types": ["Obligation"]}, "to": {"types": ["TerminationEvent"]}},
    {"type": "REFERENCES", "from": {"types": ["Clause"]}, "to": {"types": ["DefinedTerm", "Clause"]}},
  ],
}
```

EntityType fields: name (required), description, aliases, synonyms, properties
[PropertySpec{name, type="string", required=False, description}], parent, mappings,
definitions, certified. RelationType fields: type (required), description, aliases,
synonyms, certified, from/to RelationEndpoint{types=[], min_count, max_count}, properties.
Schema fields: name, version, entities, relations.
The schema is rendered into the extraction prompt as a catalog (entity/relation types +
descriptions + synonyms), so descriptions/synonyms directly steer LLM extraction quality.
Synonyms also expand retrieval seeds at balanced tier. `schema_mode="warn"` (default) records
warnings for off-schema facts; `"strict"` rejects; `"off"` ignores. Use "warn" for the sprint
(strict will fail whole batches on one creative LLM type) and count warnings.
Avoid `max_count` caps unless we want contradiction/supersede behaviour.

## IDs (gotchas, verified)

- Derived entity id: `entity_id(type, name)` = `"<slug(type)>:<canonical-name>"`, lowercase,
  punctuation stripped, whitespace -> hyphens. `entity_id("SourceSpan", "Doc 123 Span 001")`
  -> `"sourcespan:doc-123-span-001"`. Type prefix is slugified: `SourceSpan` -> `sourcespan`,
  `DefinedTerm` -> `definedterm`. Entity.type keeps original case; id prefix does not.
- Explicit ids must be `"type:name"` and are canonicalized the same way (lowercase + slug each
  side of the **first** colon). Verified: `"SourceSpan:123:span-001"` -> `"sourcespan:123:span-001"`
  (extra colons in the name part survive). Still, prefer single-colon ids we control exactly,
  e.g. `sourcespan:123-0`, `contract:123`, and store the benchmark span id in properties +
  external_ids. Never assume case is preserved in ids.
- Relation types normalize to UPPER_SNAKE: `"survivesAfter"` -> `SURVIVES_AFTER`.
- Derived relation id is a hash: `"relation:<hash>"` of (from, type, to). Explicit relation
  `id=` is accepted in RelationInput / relations.create.
- Entity name: required, non-empty, stripped; no explicit length cap found in models.
  Keep names short/label-like (span text belongs in properties, not name, or BM25 seeds and
  id derivation get unwieldy). E.g. SourceSpan name = `"123 span 0"`.
- Properties: `dict[str, JsonValue]` on entities and relations; plain JSON only, no dates
  (ISO strings), ints within +/-(2^53-1), nesting <= 64, no `__proto__` keys. Verified
  round-trip parse with int/str properties + evidence.

## Insert

```python
await graph.insert.text(
    text: str, *, source_id=None, event_time=None, metadata=None,   # metadata: dict stored on source
    instructions=None, prompts=None, schema=None, schema_mode=None,
    resolver=None, contradiction=None, replace_source=False,
    chunking="tokens",          # or "markdown"
    facts=None,                 # if given: store these facts INSTEAD of extracting; text still recorded as source
) -> InsertResult
# alias: graph.content.upsert_text ; graph.content is graph.insert

await graph.insert.facts(
    facts: Extraction | dict, *, source_id=None, event_time=None, schema=None,
    schema_mode=None, resolver=None, contradiction=None, placeholders=False,
) -> InsertResult
# alias: graph.content.upsert_facts. Idempotent upserts. References validated before writes;
# unknown endpoint fails the batch unless placeholders=True (creates placeholder entity + warning).
```

Facts dict shape (Extraction): `{"entities": [EntityInput], "relations": [RelationInput],
"preferences": [...], "decisions": [...]}` where
EntityInput = `{id?, type, name, aliases=[], external_ids={}, properties={}}` (type may be
omitted if id given; derived from id prefix, lowercased) and
RelationInput = `{id?, from_entity, type, to_entity, properties={}, event_time?,
evidence=[{source_id, chunk_id?, quote?, start_offset?, end_offset?, confidence?}], certifications=[]}`.
Evidence items without source_id inherit the call's `source_id` (insert.facts/text).
`source_id` on insert.text registers a versioned source: re-inserting same source_id with
new text creates a new source version; `replace_source=True` retires relations only the old
version stated. For benchmark ingest, one source_id per contract, insert once.
InsertResult: `{source_id, source_version, created_at, entities: [Entity], relations: [Relation],
preferences, decisions, warnings: [InsertWarning{code, message, source_id, chunk_id, merge_id}],
merges, tiers, source_diff}`.
Entity: `{id, type, name, aliases, external_ids, properties, source_count, created_at,
updated_at, relevance, placeholder, warnings}`.
Relation: `{id, revision, from_entity, type, to_entity, properties, event_time, created_at,
is_current, source_count, invalidated_at/by, certified_at/by, warnings}`.
**Relation output has no evidence field.** Evidence is separate: `graph.relations.evidence(id)`
and `graph.entities.evidence(id)` -> `Page[Evidence{source_id, source_version, chunk_id,
quote, start_offset, end_offset, confidence}]`. LLM-extracted relations carry evidence with
source_id + chunk_id (chunk offsets are stored on the evidence record); no quote/offsets are
produced by the extractor itself, so span-level provenance for extracted facts is
chunk-granular (~512 tokens) unless we map chunk offsets -> overlapping ContractNLI spans
ourselves. Deterministic facts we insert can carry exact quote + start/end offsets.

Recommended ingest per contract (two calls, both idempotent):
1. `insert.facts` with deterministic Contract + SourceSpan entities (explicit ids, offsets,
   exact text in properties) + HAS_SPAN relations with exact evidence. No LLM cost.
2. `insert.text(contract_text, source_id=f"contract-{id}", metadata={...})` for SelfGraph
   LLM extraction of Clause/Party/Obligation/... entities and typed relations.
   Extracted entities will NOT automatically link to our SourceSpan entities; the join is
   via relation evidence chunk offsets -> overlapping spans (our code), or via retrieval
   context passages. Plan the evidence-path builder around that.

## Retrieve / search / traversal

```python
await graph.retrieve(
    query: str | None = None, *, entity_ids: list[str] | None = None,  # exactly one of the two
    strategy=None,        # "bfs" | "dfs" | "ppr"; None = level default (bfs at balanced)
    depth=3, k=20,        # hops from seed; max seed entities
    max_nodes=200, budget_tokens=3000,
    as_of=None, known_at=None,
    seeds=None,           # "bm25" | "synonyms" | "embeddings"
    skip_hubs=False,      # hubs = entities with >=50 relations
    numbered=False,       # True/int: number context records, populate result.evidence
    rerank=None,          # "off" | "lexical" | "embeddings"
    context_format="prompt",
) -> RetrievalResult
```

RetrievalResult: `{reason, query, strategy, seeds: [{id, score, entity}], subgraph:
{entities: [Entity], relations: [Relation], preferences, decisions}, context: str,
tiers, hubs: [entity_id], evidence: [{n, kind, id, text}] | None (only when numbered),
context_records: [{kind: passage|relation|preference|decision|entity, id, text, labels, n}],
truncated}`.
Context includes source passages behind retrieved entities (passage records, capped at a
share of budget_tokens) plus relation/entity records. `budget_tokens` is the knob to match
the vector arm's context budget. For benchmark fairness, prefer building our answer context
from `subgraph` + span properties ourselves under an exact token cap, rather than trusting
`context` string packing; or use context_records and count tokens the same way as baseline.
Ablation (no traversal): `retrieve(..., depth=0)` if accepted, else `search()` seeds only;
verify depth=0 at runtime (require_hops may enforce >=1 for neighbors/find_path; retrieve
depth validation is int-only in client code). Fallback ablation: seeds from search() +
their SourceSpan properties, no expansion.

```python
await graph.search(query, *, types=None, kinds=None,  # kinds subset of ["entity", "passage"]
                   k=20, seeds=None, rerank=None, as_of=None, known_at=None) -> SearchResult
# SearchResult{hits: [{kind, id, score, matched, entity?, passage?: {source_id, source_version, section, text}}], tiers, reason}

await graph.neighbors(entity_id, *, depth=1, direction="both",  # "out"|"in"|"both"
                      types=None, limit=100, as_of=None, known_at=None) -> NeighborsResult
# NeighborsResult{start: Entity, neighbors: [{entity, distance}], relations: [Relation], truncated}
# types = relation-type filter. This is the bounded typed-traversal API for path building.

await graph.find_path(from_id, to_id, *, max_depth=4, direction="both", types=None,
                      as_of=None, known_at=None) -> PathResult
# PathResult{start, end, found, steps: [{relation, direction, entity}], truncated}
# One shortest path; deterministic tie-break by lowest ids. Ideal for demo evidence paths
# between two SourceSpan/Clause entities.

await graph.check_answerable(question, *, terms=None, depth=3) -> AnswerabilityReport
# LLM-free coverage check: verdict answerable|partial|uncertain|not_answerable, missing terms.
# Candidate signal for Needs-human-review vs NotMentioned. Do not over-trust; calibrate on dev.

await graph.run_cypher(query, params=None) -> CypherResult{columns, rows, counters, warnings}
# Raw, NOT namespace-scoped, bypasses versioning/provenance. Use only for smoke/proof queries
# (e.g. count nodes in HydraDB), never as the product retrieval path.
```

## Entities / relations resources

```python
await graph.entities.create(name, type, *, id=None, aliases=None, external_ids=None, properties=None) -> Entity
# fails if id exists (placeholder is filled); use insert.facts for upserts
await graph.entities.get(id) -> Entity | None
await graph.entities.list(*, type=None, name=None, cursor=None, limit=50, placeholder=None) -> Page[Entity]
await graph.entities.find(...)   # identity lookup by name/alias/external_id/similarity -> EntityMatch list
await graph.entities.evidence(id, *, cursor=None, limit=50) -> Page[Evidence]
await graph.entities.update(id, **fields) / update_many / delete(id) / delete_many(ids)
await graph.entities.merge(survivor_id, absorbed_id) / unmerge(merge_id) / merges(id)

await graph.relations.create(from_entity, type, to_entity, *, id=None, properties=None,
                             event_time=None, evidence=(), contradiction=None, placeholders=False) -> Relation
await graph.relations.get(id) -> Relation | None
await graph.relations.list(*, from_entity=None, type=None, to_entity=None, cursor=None,
                           limit=50, include_invalidated=False) -> Page[Relation]
await graph.relations.evidence(id, *, cursor=None, limit=50) -> Page[Evidence]
await graph.relations.versions(id) / certify(id, by=) / uncertify(id) / delete(id)
# Page[T] = {items: [...], next_cursor: str | None}; default limit 50, paginate for full scans.
# Also: graph.preferences, graph.decisions, graph.maintenance, graph.code (unused here),
# graph.readiness(), graph.namespaces(), graph.export_facts(), graph.diff(since, until).
```

For traversal in our own code: `relations.list(from_entity=X)` + `relations.list(to_entity=X)`
per frontier node, or `neighbors(X, depth=2, types=[...])` in one call. Prefer neighbors.

## Exact snippets for the main lane

```python
import asyncio, os
from selfgraph import HydraDBStore, LLMConfig, SelfGraph

SCHEMA = { ... }  # ontology dict above

def make_graph(contract_id: int, token: str) -> SelfGraph:
    return SelfGraph(
        store=HydraDBStore("bolt://127.0.0.1:7687", auth=("neo4j", token)),
        namespace=f"contract-{contract_id}",
        schema=SCHEMA, schema_mode="warn",
        llm=LLMConfig(provider="gemini", model="gemini-3.1-flash-lite",
                      api_key=os.environ["GEMINI_API_KEY"], temperature=0.0,
                      concurrency=8, timeout=120.0, max_retries=3),
        llm_tasks={"preferences": {"enabled": False}, "decisions": {"enabled": False}},
        level="balanced",          # + llm= => extraction llm, seeds synonyms, bfs, rerank off
        resolver="exact",          # deterministic; avoid default resolver merging distinct clauses
        contradiction="off",       # no supersede surprises during benchmark ingest
    )
# Nebius alternative: LLMConfig(provider="openai", model="<vendor/model>",
#   base_url="https://api.tokenfactory.nebius.com/v1/", api_key=...)
```

Resolver note: default resolution may merge entities across chunks (good for Party/DefinedTerm,
risky for Clause/Obligation). `resolver="exact"` is the safe sprint default; compare on dev
only if time. Contradiction "warn" is default; "off" avoids invalidating relations that
break schema caps (we set no caps, so either is fine; "off" is most predictable).

```python
async def ingest(graph, contract):  # contract: id, text, spans=[(start, end)], sha256
    cid = contract["id"]
    span_entities = [{
        "id": f"sourcespan:{cid}-{i}", "type": "SourceSpan", "name": f"{cid} span {i}",
        "external_ids": {"contractnli_span": f"{cid}:{i}"},
        "properties": {"contract_id": cid, "span_index": i, "start": s, "end": e,
                       "text": contract["text"][s:e]},
    } for i, (s, e) in enumerate(contract["spans"])]
    facts = {
        "entities": [{"id": f"contract:{cid}", "type": "Contract", "name": f"NDA {cid}",
                      "properties": {"contract_id": cid, "sha256": contract["sha256"]}},
                     *span_entities],
        "relations": [{
            "from_entity": f"contract:{cid}", "type": "HAS_SPAN",
            "to_entity": f"sourcespan:{cid}-{i}", "properties": {"span_index": i},
            "evidence": [{"source_id": f"contract-{cid}", "quote": contract["text"][s:e],
                          "start_offset": s, "end_offset": e}],
        } for i, (s, e) in enumerate(contract["spans"])],
    }
    r1 = await graph.insert.facts(facts, source_id=f"contract-{cid}")
    r2 = await graph.insert.text(contract["text"], source_id=f"contract-{cid}",
                                 metadata={"contract_id": cid, "sha256": contract["sha256"]})
    return r1, r2   # inspect r2.warnings; count entities/relations; record tiers
```

Batch size: ~82 spans/contract in one insert.facts is fine. For many contracts, one graph
instance (namespace) per contract; close each store when done or reuse one store object
across namespaces (store is namespace-agnostic; SelfGraph binds namespace). Reusing one
HydraDBStore with many SelfGraph wrappers avoids driver churn; close the store once at end.
Verify: closing a SelfGraph closes its store, so if sharing, do not `async with` per contract;
call initialize once and close the shared store at the end. (Client.close closes store.close.)

```python
async def ask(graph, hypothesis: str, budget_tokens: int):
    res = await graph.retrieve(hypothesis, depth=2, k=20, max_nodes=200,
                               budget_tokens=budget_tokens, strategy="bfs",
                               seeds="synonyms", rerank="off", numbered=True)
    span_ids = [e.properties["span_index"] for e in res.subgraph.entities
                if e.type == "SourceSpan"]
    rels = [(r.id, r.from_entity, r.type, r.to_entity) for r in res.subgraph.relations]
    return res, span_ids, rels   # res.context, res.context_records, res.evidence, res.seeds

async def path(graph, a: str, b: str):
    p = await graph.find_path(a, b, max_depth=4, direction="both")
    return [(s.relation.id, s.relation.type, s.direction, s.entity.id) for s in p.steps] if p.found else []

async def expand(graph, entity_id: str):
    nb = await graph.neighbors(entity_id, depth=2, direction="both",
                               types=["HAS_SPAN", "SUPPORTED_BY", "HAS_EXCEPTION",
                                      "QUALIFIED_BY", "SURVIVES_AFTER", "REFERENCES"],
                               limit=200)
    return nb.neighbors, nb.relations
```

## Biggest risks / unknowns to verify at first live run

1. **Extraction quality + schema adherence** with gemini-3.1-flash-lite in JSON mode:
   entity/relation types may drift off-ontology (warn mode keeps them; count warnings),
   and extracted entities are chunk-local with no SourceSpan links. The graph route's edge
   over vector RAG depends on traversal reaching span entities: seeds are BM25/synonym over
   entity names + passages, so SourceSpan names like "123 span 0" will never seed; seeding
   hits Clause/Obligation/Party names and passages, then BFS must reach SourceSpans via
   HAS_SPAN (only from Contract, a hub with ~82 edges: skip_hubs would block it; depth and
   max_nodes matter) or via evidence-chunk mapping we build. **Design retrieval so candidate
   spans come from (a) subgraph SourceSpans, (b) passage records mapped to spans, and
   (c) evidence chunk offsets of subgraph relations mapped to overlapping spans.** Test on
   one dev contract before scaling; if subgraph contains no SourceSpans, (b)+(c) carry it.
2. **Call volume**: ~12 extraction calls/contract (2 passes x ~6 chunks); 184 dev+test
   contracts ~2,200 calls before answer calls. Watch Gemini rate limits + $10 cap;
   concurrency is per-insert, parallel contracts multiply it.
3. **No token usage in InsertResult**: wrap LLM client or estimate from chunk tokens for
   cost accounting; label estimates as estimates.
4. **Non-atomic HydraDB writes**: ingest must be idempotent/re-runnable per contract;
   record per-contract completion only after read-back (entities.list count / retrieve smoke).
5. **Version skew**: PyPI 0.3.0 != GitHub main (no SQLiteStore, API may differ from web docs).
   Pin 0.3.0 everywhere; if main lane installs unpinned later it may get a different API.
6. **Namespace-per-contract at scale** (184 namespaces in one HydraDB graph) is untested here;
   smoke with 2-3 contracts first. Fallback: one namespace per split + contract_id property
   filtering in our code (retrieve has no property filter, so isolation would be ours to enforce).
7. `retrieve(depth=0)` ablation acceptance unverified; fallback is search()-only seeds.
