# ClauseTrace demo

Single self-contained static page: `index.html` (inline CSS/JS, no external
CDN, fonts, or build step). Product-first layout: problem and audience,
workflow (pick NDA → ask → verdict + exact quotes + typed graph path → click
citation), how-it-works stages (SelfGraph extraction, HydraDB persistence,
provenance join, typed traversal, same-model answer), the contract ontology,
and the Needs-human-review failure state, followed by the interactive
contract/hypothesis/arm explorer and the measured-only benchmark scorecard.
The terminal equivalent is `python -m clausetrace.cli ask` (see root README).

## Run it

```bash
cd demo
python3 -m http.server 8000
# open http://127.0.0.1:8000/
```

Opening `index.html` directly from disk also works, but browsers may block the
`fetch("demo_data.json")` under `file://`; in that case the page falls back to
the embedded sample (see below). Serving over HTTP is the supported path.

## Data: `demo_data.json`

If `demo_data.json` exists next to `index.html`, the page loads it. If it is
absent or malformed, the page renders an embedded **SAMPLE** object: one
fictional mini-NDA, clearly badged "SAMPLE DATA — fictional, not benchmark
results", with sample answers that exist only to exercise the UI. Sample
content is never a benchmark result.

Schema:

```json
{
  "contracts": [
    {
      "contract_id": "123",
      "file_name": "example.pdf",
      "text": "full original contract text",
      "spans": [
        {"span_id": "123:0", "index": 0, "start": 0, "end": 24, "text": "NON-DISCLOSURE AGREEMENT"}
      ]
    }
  ],
  "hypotheses": [
    {"hypothesis_id": "nda-19", "text": "Some obligations of Agreement may survive termination of Agreement."}
  ],
  "results": [
    {
      "contract_id": "123",
      "hypothesis_id": "nda-19",
      "arm": "graph",
      "label": "Entailment",
      "rationale": "Short explanation grounded in the supplied evidence.",
      "evidence_span_ids": ["123:41"],
      "path": [
        {"from": "Agreement", "type": "HAS_SPAN", "to": "123:41"},
        {"from": "123:41", "type": "SUPPORTED_BY", "to": "Obligation: confidentiality"},
        {"from": "Obligation: confidentiality", "type": "SURVIVES_AFTER", "to": "TerminationEvent"}
      ]
    }
  ],
  "metrics": {
    "vector": {"accuracy": 0.0, "macro_f1": 0.0,
               "evidence_precision": 0.0, "evidence_recall": 0.0, "evidence_f1": 0.0,
               "latency_median_ms": 0, "latency_p95_ms": 0,
               "cost_per_question_usd": 0.0, "index_cost_usd": 0.0},
    "graph":  {"accuracy": 0.0, "macro_f1": 0.0,
               "evidence_precision": 0.0, "evidence_recall": 0.0, "evidence_f1": 0.0,
               "latency_median_ms": 0, "latency_p95_ms": 0,
               "cost_per_question_usd": 0.0, "index_cost_usd": 0.0}
  },
  "run": {
    "run_id": "frozen run identifier",
    "model": "answer/extraction model id",
    "dataset_sha256": "canonical ContractNLI archive SHA-256",
    "config_hash": "frozen configuration hash"
  }
}
```

Notes for whoever generates `demo_data.json`:

- `arm` is `"graph"` or `"vector"`. A missing result for the selected
  contract/hypothesis/arm renders as **Needs human review**, never as
  `NotMentioned`. The same applies to any label outside
  `Entailment | Contradiction | NotMentioned`.
- `evidence_span_ids` must reference spans in that contract's `spans`
  inventory. Clicking an evidence quote highlights `text[start:end]` in the
  contract pane, so offsets must be exact character offsets into `text`.
- `path` edges are `{from, type, to}`. Consecutive edges where `to` equals the
  next edge's `from` render as one connected chain of node chips with typed
  edge labels; otherwise each edge renders on its own row. Node names ending
  in `:<digits>` are styled as source-span nodes. Vector-arm results should
  carry `"path": []`.
- `metrics` may be `null` (or omitted) before the frozen evaluation run; the
  scorecard then shows an explicit "Benchmark pending" state. Do not put
  placeholder numbers in `metrics` — only measured values from a real run.
  CamelCase aliases (`macroF1`, `evidenceF1`, `latencyMedianMs`, …) are also
  accepted.
- `run` may be `null` before a frozen run exists; the footer then says run
  metadata is pending.
- Gold ContractNLI labels/evidence must never be written into
  `demo_data.json` as if they were system predictions. Only system outputs
  belong in `results`.
