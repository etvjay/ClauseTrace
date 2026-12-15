"""ClauseTrace graph arm: SelfGraph extraction persisted in real HydraDB.

Ingest per contract (idempotent, re-runnable):
  1. deterministic Contract + SourceSpan entities + HAS_SPAN (exact offsets/quotes)
  2. SelfGraph insert.text LLM extraction with the NDA ontology (Gemini client)
  3. deterministic SUPPORTED_BY provenance join: extracted entity -> every
     SourceSpan whose exact text contains the entity name/alias (capped)
Retrieval: SelfGraph retrieve (synonym seeds + BFS traversal) -> ranked spans.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from selfgraph import HydraDBStore, SelfGraph

from . import config
from .data import ContractInput, SourceSpan
from .gemini import LEDGER, SelfGraphGeminiLLM

ROOT = Path(__file__).resolve().parents[2]
TOKEN_PATH = ROOT / ".hydradb" / "auth-token"
LINK_CACHE = ROOT / "artifacts" / "cache" / "graph_links"

SCHEMA = {
    "name": "clausetrace-nda", "version": "1",
    "entities": [
        {"name": "Contract", "description": "The non-disclosure agreement itself",
         "synonyms": ["agreement", "nda"]},
        {"name": "SourceSpan", "description": "One sentence or list item of the contract text",
         "synonyms": ["passage", "clause text"]},
        {"name": "Clause", "description": "A legal clause, section or provision of the agreement",
         "synonyms": ["provision", "section", "article"]},
        {"name": "Party", "description": "A person or organisation bound by or benefiting from the agreement",
         "synonyms": ["disclosing party", "receiving party", "affiliate", "adviser", "representative"]},
        {"name": "DefinedTerm", "description": "A capitalised term expressly defined in the agreement",
         "synonyms": ["confidential information", "definition"]},
        {"name": "Obligation", "description": "A duty the agreement imposes, e.g. keep confidential, return, destroy, not disclose",
         "synonyms": ["duty", "requirement", "shall", "must", "undertaking"]},
        {"name": "Exception", "description": "A carve-out or exclusion limiting an obligation",
         "synonyms": ["carve-out", "exclusion", "does not apply", "except"]},
        {"name": "Condition", "description": "A trigger or condition attached to an obligation or right",
         "synonyms": ["if", "upon", "provided that", "subject to"]},
        {"name": "Duration", "description": "A time period, term, expiry or survival period",
         "synonyms": ["term", "period", "years", "survival", "expiry"]},
        {"name": "TerminationEvent", "description": "Termination or expiry of the agreement",
         "synonyms": ["termination", "expiry", "ends"]},
    ],
    "relations": [
        {"type": "HAS_SPAN", "from": {"types": ["Contract"]}, "to": {"types": ["SourceSpan"]}},
        {"type": "SUPPORTED_BY", "description": "Fact is grounded in this exact source span",
         "from": {"types": ["Clause", "Obligation", "Exception", "Party", "DefinedTerm",
                            "Condition", "Duration", "TerminationEvent"]},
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
        {"type": "REFERENCES", "from": {"types": ["Clause", "Obligation"]},
         "to": {"types": ["DefinedTerm", "Clause"]}},
        {"type": "PERMITS", "description": "Agreement permits a party to do something, e.g. disclose to affiliates",
         "from": {"types": ["Clause", "Obligation"]}, "to": {"types": ["Party", "Obligation"]}},
    ],
}

_STORE = None


def store() -> HydraDBStore:
    global _STORE
    if _STORE is None:
        token = TOKEN_PATH.read_text().strip()
        _STORE = HydraDBStore(config.HYDRADB_BOLT, auth=("neo4j", token),
                              connection_acquisition_timeout=120.0,
                              connection_timeout=30.0, max_connection_pool_size=50)
    return _STORE


def namespace(contract: ContractInput) -> str:
    return f"{contract.split or 'x'}-contract-{contract.contract_id}-or1"


def make_graph(contract: ContractInput) -> SelfGraph:
    return SelfGraph(
        store=store(), namespace=namespace(contract),
        schema=SCHEMA, schema_mode="warn",
        llm=SelfGraphGeminiLLM(purpose="graph_extraction"),
        llm_tasks={"preferences": {"enabled": False}, "decisions": {"enabled": False}},
        level="balanced", resolver="exact", contradiction="off",
    )


def span_entity_id(contract: ContractInput, span: SourceSpan) -> str:
    return f"sourcespan:{contract.contract_id}-{span.index}"


async def _list_all(graph, resource, **kw):
    items, cursor = [], None
    while True:
        page = await resource.list(limit=200, cursor=cursor, **kw)
        items.extend(page.items)
        cursor = page.next_cursor
        if not cursor:
            return items


async def ingest(contract: ContractInput, force: bool = False) -> dict:
    """Ingest one contract. Skips extraction if link cache exists (resume-safe)."""
    LINK_CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = LINK_CACHE / f"{namespace(contract)}.json"
    if cache_file.exists() and not force:
        return {**json.loads(cache_file.read_text()), "skipped": True}
    cid = contract.contract_id
    graph = make_graph(contract)
    await graph.initialize()
    t0 = time.time()
    before = LEDGER.snapshot()
    facts = {
        "entities": [{"id": f"contract:{cid}", "type": "Contract", "name": f"NDA {cid}",
                      "properties": {"contract_id": cid, "sha256": contract.text_sha256,
                                     "file_name": contract.file_name}}] + [{
            "id": span_entity_id(contract, s), "type": "SourceSpan",
            "name": f"{cid} span {s.index}",
            "external_ids": {"contractnli_span": s.span_id},
            "properties": {"contract_id": cid, "span_index": s.index, "span_id": s.span_id,
                           "start": s.start, "end": s.end, "text": s.text},
        } for s in contract.spans],
        "relations": [{
            "from_entity": f"contract:{cid}", "type": "HAS_SPAN",
            "to_entity": span_entity_id(contract, s),
            "properties": {"span_index": s.index},
            "evidence": [{"source_id": f"contract-{cid}", "quote": s.text,
                          "start_offset": s.start, "end_offset": s.end}],
        } for s in contract.spans],
    }
    r1 = await graph.insert.facts(facts, source_id=f"contract-{cid}")
    r2 = await graph.insert.text(
        contract.text, source_id=f"contract-{cid}",
        metadata={"contract_id": cid, "sha256": contract.text_sha256, "split": contract.split})
    warnings = [{"code": w.code, "message": (w.message or "")[:240]} for w in (r1.warnings or [])] + [{"code": w.code, "message": (w.message or "")[:240]} for w in (r2.warnings or [])]

    # Provenance join: extracted entity -> spans containing its name/alias.
    entities = await _list_all(graph, graph.entities)
    extracted = [e for e in entities if e.type not in ("Contract", "SourceSpan")]
    span_texts = [(s, s.text.lower()) for s in contract.spans]
    links: dict[str, list[str]] = {}
    link_relations = []
    for e in extracted:
        names = [e.name] + list(e.aliases or [])
        hits: list[SourceSpan] = []
        for name in names:
            n = name.strip().lower()
            if len(n) < 4:
                continue
            for s, low in span_texts:
                if n in low and s not in hits:
                    hits.append(s)
        hits = hits[:5]
        if hits:
            links[e.id] = [s.span_id for s in hits]
            for s in hits:
                link_relations.append({
                    "from_entity": e.id, "type": "SUPPORTED_BY",
                    "to_entity": span_entity_id(contract, s),
                    "properties": {"join": "name-in-span-text"},
                    "evidence": [{"source_id": f"contract-{cid}", "quote": s.text,
                                  "start_offset": s.start, "end_offset": s.end}],
                })
    if link_relations:
        r3 = await graph.insert.facts({"entities": [], "relations": link_relations},
                                      source_id=f"contract-{cid}")
        warnings += [{"code": w.code, "message": (w.message or "")[:240]} for w in (r3.warnings or [])]
    relations = await _list_all(graph, graph.relations)
    after = LEDGER.snapshot()
    info = {
        "contract_id": cid, "split": contract.split, "namespace": namespace(contract),
        "spans": len(contract.spans), "entities": len(entities),
        "extracted_entities": len(extracted), "relations": len(relations),
        "supported_by_links": len(link_relations), "linked_entities": len(links),
        "warnings": warnings, "tiers": r2.tiers,
        "ingest_latency_s": round(time.time() - t0, 2),
        "extraction_cost_usd": round(after["spent_usd"] - before["spent_usd"], 6),
        "extraction_calls": after["calls"] - before["calls"],
        "links": links, "skipped": False,
    }
    cache_file.write_text(json.dumps(info))
    return info


def load_links(contract: ContractInput) -> dict:
    f = LINK_CACHE / f"{namespace(contract)}.json"
    return json.loads(f.read_text()) if f.exists() else {}


EXTRACTED_TYPES = ["Clause", "Party", "DefinedTerm", "Obligation", "Exception",
                   "Condition", "Duration", "TerminationEvent", "Thing", "Document"]


async def retrieve_ranked(contract: ContractInput, hypothesis: str,
                          depth: int = config.GRAPH_DEPTH,
                          mode: str = "hybrid", k: int = config.GRAPH_K) -> tuple[list, dict]:
    """Graph retrieval: SelfGraph search seeds + HydraDB neighbors traversal.

    Note: graph.retrieve() context packing measured 3.5s/query on HydraDB
    (full scans); search+neighbors traversal over the same persisted graph
    measures ~0.3s/query with the same subgraph. We traverse with neighbors
    and pack spans ourselves under the shared budget. Disclosed in report.
    depth=0 is the no-traversal ablation (seeds + provenance links only).
    """
    graph = make_graph(contract)
    await graph.initialize()
    t0 = time.time()
    hits = await graph.search(hypothesis, types=EXTRACTED_TYPES, kinds=["entity"],
                              k=k, seeds="synonyms", rerank="off")
    seeds = [(h.id, float(getattr(h, "score", 1.0) or 1.0))
             for h in hits.hits if getattr(h, "id", None)]
    span_seeds = []
    if mode == "hybrid":
        shits = await graph.search(hypothesis, types=["SourceSpan"], kinds=["entity"],
                                   k=k, seeds="synonyms", rerank="off")
        span_seeds = [(h.id, float(getattr(h, "score", 1.0) or 1.0))
                      for h in shits.hits if getattr(h, "id", None)]
    links = load_links(contract).get("links", {})
    span_by_id = {s.span_id: s for s in contract.spans}
    scores: dict[str, float] = {}
    entity_names: dict[str, dict] = {}
    relations_by_id: dict[str, dict] = {}

    def bump(span_id: str, w: float):
        if span_id in span_by_id:
            scores[span_id] = scores.get(span_id, 0.0) + w

    if depth > 0 and seeds:
        results = await asyncio.gather(*[
            graph.neighbors(sid, depth=depth, direction="both", limit=200)
            for sid, _ in seeds])
    else:
        results = []
    for (sid, seed_score), res in zip(seeds, results):
        w_seed = 2.0 + seed_score
        entity_names[sid] = {"type": res.start.type, "name": res.start.name}
        for span_id in links.get(sid, []):
            bump(span_id, w_seed)
        for n in res.neighbors:
            e, dist = n.entity, n.distance
            entity_names[e.id] = {"type": e.type, "name": e.name}
            w = w_seed / (1.0 + dist)
            if e.type == "SourceSpan":
                bump(e.properties.get("span_id", ""), w)
            elif e.type != "Contract":
                for span_id in links.get(e.id, []):
                    bump(span_id, w * 0.5)
        for r in res.relations:
            relations_by_id[r.id] = {"id": r.id, "from": r.from_entity,
                                     "type": r.type, "to": r.to_entity}
    if depth == 0:
        for sid, seed_score in seeds:
            for span_id in links.get(sid, []):
                bump(span_id, 2.0 + seed_score)
    # SourceSpan seeds: BM25 over span text stored in the graph; direct score.
    for sid, seed_score in span_seeds:
        idx = sid.rsplit("-", 1)[-1]
        bump(f"{contract.contract_id}:{idx}", 2.0 + seed_score)
    latency = time.time() - t0
    terms = {t for t in re.findall(r"[a-z]{4,}", hypothesis.lower())}
    ranked = []
    for span_id, score in scores.items():
        s = span_by_id[span_id]
        overlap = len(terms & set(re.findall(r"[a-z]{4,}", s.text.lower())))
        ranked.append((s, score + 0.01 * overlap))
    ranked.sort(key=lambda x: (-x[1], x[0].index))
    relations = list(relations_by_id.values())
    info = {
        "retrieval_latency_s": round(latency, 3),
        "seeds": [{"id": sid, "score": sc} for sid, sc in seeds],
        "subgraph_entities": len(entity_names),
        "subgraph_relations": len(relations),
        "relations": relations,
        "entity_names": entity_names,
        "candidate_spans": len(ranked),
        "truncated": False,
        "tiers": {"seeds": "synonyms", "traversal": f"neighbors-depth{depth}",
                  "rerank": "off"},
    }
    return ranked, info


def build_path(evidence_span_ids: list[str], contract: ContractInput, info: dict) -> list[dict]:
    """Typed relations connecting extracted entities to the evidence spans."""
    evidence_entities = {f"sourcespan:{contract.contract_id}-{sid.split(':')[-1]}"
                         for sid in evidence_span_ids}
    path, seen = [], set()
    for r in info.get("relations", []):
        if r["type"] == "HAS_SPAN":
            continue
        if r["to"] in evidence_entities or r["from"] in evidence_entities:
            key = (r["from"], r["type"], r["to"])
            if key not in seen:
                seen.add(key)
                path.append({**r,
                             "from_name": info["entity_names"].get(r["from"], {}).get("name", r["from"]),
                             "to_name": info["entity_names"].get(r["to"], {}).get("name", r["to"])})
    # Add one hop of entity-entity relations feeding those entities.
    frontier = {p["from"] for p in path}
    for r in info.get("relations", []):
        if r["type"] in ("HAS_SPAN", "SUPPORTED_BY"):
            continue
        if r["to"] in frontier or r["from"] in frontier:
            key = (r["from"], r["type"], r["to"])
            if key not in seen:
                seen.add(key)
                path.append({**r,
                             "from_name": info["entity_names"].get(r["from"], {}).get("name", r["from"]),
                             "to_name": info["entity_names"].get(r["to"], {}).get("name", r["to"])})
    return path[:24]


async def smoke() -> dict:
    from .data import load_split
    split = load_split(ROOT / "data" / "contract-nli.zip", "dev")
    contract = split.contracts[0]
    info = await ingest(contract)
    hyp = split.hypotheses[0]
    ranked, rinfo = await retrieve_ranked(contract, hyp.text)
    return {"ingest": {k: v for k, v in info.items() if k != "links"},
            "hypothesis": hyp.text,
            "top_spans": [(s.span_id, round(sc, 2), s.text[:100]) for s, sc in ranked[:5]],
            "retrieve": {k: v for k, v in rinfo.items() if k not in ("relations", "entity_names")},
            "relations_sample": rinfo["relations"][:8],
            "ledger": LEDGER.snapshot()}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(smoke()), indent=1, default=str))
