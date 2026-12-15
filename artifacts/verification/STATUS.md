# STATUS — ClauseTrace sprint

Last updated: 2026-12-15 ~01:54 WAT. Deadline: Tue 15 Dec 2026 04:30 WAT
(Prove It: HydraDB Hackathon). Organizer guidance received 2026-12-14:
product first, internal implementation strong enough to beat RAG on
benchmarks. Official test run is complete; numbers below are measured.

## Where things stand

- **Product surface:** Harvey-style split workspace in `demo/index.html`
  (left ask rail, right document surface with verdict, citation pills,
  evidence offsets, graph path, highlighted agreement), greyscale with red
  reserved for source; benchmark explorer and scorecard below.
  `demo/demo_data.json` regenerated from the test run. Live ask-your-NDA
  web app in `src/clausetrace/web.py`; product CLI in
  `src/clausetrace/cli.py`.
- **Provider:** direct Gemini key proved free-tier at scale; Jason
  redirected to OpenRouter (key limit $50, spend cap $15): same
  `google/gemini-3.1-flash-lite` for extraction + answers both arms,
  `google/gemini-embedding-2` baseline embeddings, actual per-call cost
  recorded from provider responses.
- **Graph:** 61/61 dev and 123/123 test contracts ingested into HydraDB
  via SelfGraph (test extraction $1.196973, 1,289 calls, avg 158.0
  entities / 210.2 relations / 88.1 SUPPORTED_BY links per contract).
  Retrieval = SelfGraph search seeds (hybrid extracted-entity + SourceSpan)
  + typed neighbour traversal depth 3 (dev-tuned, frozen before test).
- **Official test measured (run `test1`, frozen config):** vector accuracy
  0.8283, macro-F1 0.7797, evidence P/R/F1 0.8630/0.5923/0.7025, retrieval
  recall 0.9122, median/p95 latency 15.227s/19.059s under parallel load,
  answer cost $1.171485. Graph accuracy 0.8101, macro-F1 0.7633, evidence
  0.8469/0.5337/0.6548, retrieval recall 0.8078, median/p95
  26.638s/37.799s, answer cost $1.207159, index $1.196973, amortised
  $0.001150/question. Zero failed predictions both arms.
- **Win check: NOT met.** Evidence F1 delta -4.8 points (needed +3),
  macro-F1 delta -1.6 points (tolerance -1). Superiority not claimed; no
  tuning on test.
- **Ablation:** graph without traversal retrieval recall 0.7775 vs 0.8078
  with depth-3 traversal (+3.0 points from traversal).
- **Replay:** `make eval-replay` reproduces accuracy, macro-F1 and
  evidence F1 exactly for both arms from saved predictions.
- **Path examples:** 350 test predictions with >=2 evidence spans and >=3
  path edges; three verified examples with offsets in `final_report.md`.
- **Submission route:** still unconfirmed publicly; Luma page has no
  form/rubric, HydraDB pattern is Discord-first. Packaging to the
  prior-edition pattern (form + demo video <=3 min + public repo).

## Milestones

| Milestone | State | Evidence / notes |
|---|---|---|
| M0 — Repository and environment | DONE | git init before product code |
| M1 — HydraDB + SelfGraph vertical slice | DONE | HydraDB 0.5.0 local, SelfGraph 0.3.0, smoke passed |
| M2 — ContractNLI loader + leakage-safe evaluator | DONE | Archive SHA-256 `e03fc77b…6287b`; gold isolated |
| M3 — Fair vector RAG baseline + shared answer layer | DONE | 28 tests green |
| M4 — Graph ingestion/retrieval + provenance paths | DONE | dev + test ingestion complete |
| M5 — Dev evaluation, tune, freeze | DONE | config frozen, hashes in README/report |
| M6 — Official test evaluation + replay | DONE | run `test1`, both arms 2,091, replay exact |
| M7 — Demo, README, GTM, submission packaging | IN PROGRESS | demo/README/report updated; remaining: demo video, public repo, submission form via Discord |

## P0 gates (spec/GOAL.md)

All five PASS on artifact evidence in `final_report.md` (G1 real stack,
G2 benchmark/no leakage, G3 fair baseline, G4 graph contribution incl.
ablation + path examples, G5 reproducible evaluation incl. exact replay).
Gate pass is about implementation and protocol integrity; the
pre-registered benchmark win condition was not met and is reported as a
negative result.

## Risks

- Submission instructions not yet obtained (Discord check is Jason's
  action); treat 04:30 WAT as hard close.
- VM restarts kill HydraDB; restart via `infra/run_hydradb.sh`, verify
  readyz before trusting live ask.
- Vector embedding index cost was not persisted into the finalised
  metrics artifact; vector amortised total is not claimed.

## Next action

Demo video (<=3 min, product-first, honest test numbers), public repo
hygiene check, submission via confirmed route before 04:30 WAT.
