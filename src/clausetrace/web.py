"""ClauseTrace live web demo: ask a real NDA over the website.

Stdlib-only server (no framework dependency):

    PYTHONPATH=src .venv-sg/bin/python -m clausetrace.web --port 8000
    # then open http://127.0.0.1:8000/

Serves demo/ statically plus a small JSON API:

  GET  /api/health
       -> {hydradb: bool, model, embed_model}
  POST /api/ask {text, question}
       Upload/paste path: split the text into offset-exact spans, ingest it
       into SelfGraph/HydraDB (namespace derived from the text hash, so a
       repeat ask on the same NDA reuses the persisted graph), traverse,
       answer with the shared model/prompt.
       -> {label, rationale, evidence:[{span_id,quote,start,end}], path,
           seeds, spans, latency, cost, ...}
  POST /api/ask_contract {split, contract_id, hypothesis_id, arm}
       Benchmark NDA path: cached retrieval when present (vector always,
       graph when the retrieval cache exists), else live graph traversal.

Any retrieval/provenance/model failure returns {label: null, error: ...},
which the UI renders as "Needs human review" — never NotMentioned.
Local demo only: binds 127.0.0.1 by default, no auth. Decision support,
not legal advice.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = ROOT / "demo"
DATA_PATH = ROOT / "data" / "contract-nli.zip"
CACHE = ROOT / "artifacts" / "cache"
MAX_TEXT_CHARS = 200_000
MAX_BODY_BYTES = 1_500_000

import threading as _threading
_LOOP = None
_LOOP_LOCK = _threading.Lock()

def _run(coro):
    """Run graph coroutines on one dedicated loop: the shared HydraDB driver
    binds futures to the loop that first used it."""
    global _LOOP
    with _LOOP_LOCK:
        if _LOOP is None or _LOOP.is_closed():
            _LOOP = asyncio.new_event_loop()
            _threading.Thread(target=_LOOP.run_forever, daemon=True).start()
    return asyncio.run_coroutine_threadsafe(coro, _LOOP).result(timeout=300)

HYDRADB_READYZ = "http://127.0.0.1:9090/readyz"

_split_cache: dict = {}


# --------------------------------------------------------------------------
# Uploaded-text span splitting (exact offsets, like the benchmark inventory)
# --------------------------------------------------------------------------

_SENTENCE_RE = re.compile(r"[^.!?;\n]+(?:[.!?;]+|$)", re.MULTILINE)


def split_spans(contract_id: int, text: str):
    """Paragraph/sentence spans with text[start:end] == span.text exactly."""
    from .data import SourceSpan

    spans = []
    # Paragraphs first (blank-line separated), then sentences inside each.
    pos = 0
    for para in re.split(r"(\n\s*\n)", text):
        para_start = pos
        pos += len(para)
        if not para.strip():
            continue
        for m in _SENTENCE_RE.finditer(para):
            chunk, start = m.group(0), para_start + m.start()
            # Hard-split very long chunks at whitespace near 800 chars.
            while len(chunk) > 900:
                cut = chunk.rfind(" ", 0, 900)
                if cut < 200:
                    cut = 900
                _append_span(spans, contract_id, text, start, start + cut)
                chunk, start = chunk[cut:], start + cut
            _append_span(spans, contract_id, text, start, start + len(chunk))
    # Merge tiny fragments ("1.", "Section 2") into the following span so
    # numbered clauses stay whole; offsets remain exact.
    merged: list = []
    for s in spans:
        if merged and len(merged[-1].text) < 25:
            prev = merged.pop()
            merged.append(SourceSpan(
                span_id=prev.span_id, index=prev.index, start=prev.start,
                end=s.end, text=text[prev.start:s.end]))
        else:
            merged.append(s)
    return tuple(
        SourceSpan(span_id=f"{contract_id}:{i}", index=i, start=s.start,
                   end=s.end, text=s.text)
        for i, s in enumerate(merged))


def _append_span(spans: list, contract_id: int, text: str, start: int, end: int):
    from .data import SourceSpan

    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if end - start < 2:
        return
    idx = len(spans)
    # NOTE: span_id is "<contract_id>:<index>", not "upload:<index>":
    # graph_arm.retrieve_ranked bumps SourceSpan seeds as f"{contract_id}:{idx}"
    # and build_path parses the index after the last colon. The hash-derived
    # contract_id (>= 1e9) keeps upload ids distinct from benchmark ids.
    spans.append(SourceSpan(span_id=f"{contract_id}:{idx}", index=idx,
                            start=start, end=end, text=text[start:end]))


def contract_from_upload(text: str):
    from .data import ContractInput, sha256_text

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    contract_id = 1_000_000_000 + int(digest[:12], 16) % 900_000_000
    spans = split_spans(contract_id, text)
    if not spans:
        raise ValueError("no readable text found in the uploaded NDA")
    return ContractInput(contract_id=contract_id, file_name="uploaded-nda.txt",
                         text=text, spans=spans, text_sha256=sha256_text(text),
                         split="upload")


# --------------------------------------------------------------------------
# Ask pipelines (pure-ish functions so tests can mock the paid answer call)
# --------------------------------------------------------------------------

def _result_payload(contract, question, ranked, info, arm, t0, extra_cost=0.0,
                    ingest_info=None):
    from . import config, graph_arm
    from .answer import answer_question, pack_context

    packed = pack_context(ranked, config.CONTEXT_BUDGET_TOKENS)
    if not packed:
        raise RuntimeError("retrieval returned no candidate spans")
    result = answer_question(question, packed, purpose=f"web_{arm}")
    path = []
    if arm == "graph":
        path = [{"from": e.get("from_name", e["from"]),
                 "to": e.get("to_name", e["to"]),
                 "type": e["type"], "from_id": e["from"], "to_id": e["to"]}
                for e in graph_arm.build_path(result["evidence_span_ids"],
                                              contract, info)]
    usage = result.get("usage") or {}
    names = info.get("entity_names", {})
    return {
        "label": result["label"],
        "rationale": result["rationale"],
        "arm": arm,
        "question": question,
        "contract_id": contract.contract_id,
        "evidence": [
            {"span_id": s.span_id, "quote": s.text, "start": s.start, "end": s.end}
            for s in (contract.span_by_id(sid)
                      for sid in result["evidence_span_ids"])],
        "path": path,
        "seeds": [{"id": s["id"], "score": s.get("score"),
                   "name": names.get(s["id"], {}).get("name", s["id"])}
                  for s in info.get("seeds", [])],
        "spans": [{"span_id": s.span_id, "index": s.index, "start": s.start,
                   "end": s.end, "text": s.text} for s in contract.spans],
        "retrieved_span_ids": [s.span_id for s in packed],
        "limitations": result.get("limitations", []),
        "ingest": ({k: ingest_info.get(k) for k in
                    ("namespace", "entities", "relations", "supported_by_links",
                     "skipped", "extraction_cost_usd")}
                   if ingest_info else None),
        "latency": {"total_s": round(time.time() - t0, 3),
                    "retrieval_s": info.get("retrieval_latency_s"),
                    "answer_s": usage.get("latency_s")},
        "cost": {"total_usd": round(extra_cost + (usage.get("cost_usd") or 0), 6),
                 "answer_usd": usage.get("cost_usd"),
                 "ingest_usd": round(extra_cost, 6) if extra_cost else 0},
        "usage": usage,
    }


def handle_ask(payload: dict) -> dict:
    """POST /api/ask — uploaded/pasted NDA + free-text question."""
    from . import graph_arm

    text = str(payload.get("text") or "")
    question = str(payload.get("question") or "").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"NDA text too long: {len(text)} chars "
                         f"(limit {MAX_TEXT_CHARS})")
    if len(text.strip()) < 200:
        raise ValueError("NDA text too short — paste or upload the full agreement")
    if not question:
        raise ValueError("question is required")
    t0 = time.time()
    contract = contract_from_upload(text)
    ingest_info = _run(graph_arm.ingest(contract))
    ranked, info = _run(graph_arm.retrieve_ranked(contract, question))
    ingest_cost = 0.0 if ingest_info.get("skipped") else \
        float(ingest_info.get("extraction_cost_usd") or 0)
    return _result_payload(contract, question, ranked, info, "graph", t0,
                           extra_cost=ingest_cost, ingest_info=ingest_info)


def _load_split(split: str):
    if split not in _split_cache:
        from .data import load_split
        if not DATA_PATH.exists():
            raise RuntimeError(f"dataset archive not found: {DATA_PATH}")
        _split_cache[split] = load_split(DATA_PATH, split)
    return _split_cache[split]


def _cached_ranked(contract, hypothesis_id: str, split: str, arm: str):
    cache = CACHE / f"retrieval-{split}-{arm}.jsonl"
    if not cache.exists():
        return None, None
    for line in cache.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["contract_id"] == contract.contract_id and \
                row["hypothesis_id"] == hypothesis_id:
            by_id = {s.span_id: s for s in contract.spans}
            ranked = [(by_id[sid], float(sc))
                      for sid, sc in zip(row["ranked_span_ids"],
                                         row.get("scores") or
                                         [1.0] * len(row["ranked_span_ids"]))
                      if sid in by_id]
            info = {"retrieval_latency_s": row.get("retrieval_latency_s"),
                    "seeds": row.get("seeds", []),
                    "relations": row.get("relations", []),
                    "entity_names": row.get("entity_names", {}),
                    "candidate_spans": len(ranked), "source": str(cache)}
            return ranked, info
    return None, None


def handle_ask_contract(payload: dict) -> dict:
    """POST /api/ask_contract — benchmark NDA, cached retrieval if present."""
    split_name = str(payload.get("split") or "dev")
    arm = str(payload.get("arm") or "graph")
    if arm not in ("graph", "vector"):
        raise ValueError(f"unknown arm {arm!r} (expected graph|vector)")
    split = _load_split(split_name)
    contract = split.contract_by_id(payload.get("contract_id"))
    hyp_id = str(payload.get("hypothesis_id") or "")
    hyp = next((h for h in split.hypotheses if h.hypothesis_id == hyp_id), None)
    if hyp is None:
        raise ValueError(f"unknown hypothesis {hyp_id!r}")
    t0 = time.time()
    ranked, info = _cached_ranked(contract, hyp_id, split_name, arm)
    if ranked is None:
        if arm == "vector":
            raise RuntimeError(
                f"no cached vector retrieval for {split_name} contract "
                f"{contract.contract_id} / {hyp_id} (run run_eval retrieve)")
        from . import graph_arm
        ranked, info = _run(graph_arm.retrieve_ranked(contract, hyp.text))
    out = _result_payload(contract, hyp.text, ranked, info, arm, t0)
    out.update({"split": split_name, "hypothesis_id": hyp_id,
                "file_name": contract.file_name})
    return out


def handle_health() -> dict:
    from . import config

    hydradb = False
    try:
        with urllib.request.urlopen(HYDRADB_READYZ, timeout=2) as resp:
            hydradb = resp.status == 200
    except Exception:
        hydradb = False
    return {"hydradb": hydradb, "model": config.active_model(),
            "embed_model": config.EMBED_MODEL, "provider": config.active_provider()}


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DEMO_DIR), **kwargs)

    def log_message(self, fmt, *args):  # keep the demo terminal readable
        print(f"{self.address_string()} {fmt % args}")

    def _json(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/health":
            self._json(200, handle_health())
        elif self.path.startswith("/api/"):
            self._json(404, {"label": None, "error": f"unknown endpoint {self.path}"})
        else:
            super().do_GET()

    def do_POST(self):
        path = self.path.split("?")[0]
        handlers = {"/api/ask": handle_ask,
                    "/api/ask_contract": handle_ask_contract}
        if path not in handlers:
            self._json(404, {"label": None, "error": f"unknown endpoint {path}"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                raise ValueError(f"request body too large ({length} bytes)")
            payload = json.loads(self.rfile.read(length) or b"{}")
            self._json(200, handlers[path](payload))
        except Exception as exc:  # failure state, never NotMentioned
            self._json(200, {"label": None,
                             "error": f"{type(exc).__name__}: {exc}"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clausetrace.web",
        description="ClauseTrace live demo server (demo/ + /api/ask).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"ClauseTrace live demo: http://{args.host}:{args.port}/  "
          f"(health: /api/health, ask: POST /api/ask)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
