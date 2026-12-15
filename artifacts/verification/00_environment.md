# M0 Environment (2026-12-14 ~21:47 WAT)
- Repo: ~/workspace/clausetrace, git init before product code (Jason build rule)
- Python 3.12.3, Node v24.22.1, git 2.43.0; no Docker/Cargo/uv on VM
- HydraDB: official ghcr.io/hydra-db/hydradb:0.5.0 image layers pulled from GHCR, SHA-256 verified per layer, extracted with Jason approval 21:44 WAT, graph-node running locally (infra/run_hydradb.sh), Bolt 127.0.0.1:7687, HTTP 8443, admin 9090 readyz 200. Binary internal version string: 0.1.0+58390740c6d7 (image tag 0.5.0).
- Smoke: HTTP Cypher CREATE (a:Smoke)-[:LINKS]->(b) then MATCH returned name=clausetrace, b=2. Real persisted write/read.
- Dataset: canonical ContractNLI archive audited, see 02_dataset_audit.md
- Providers: see providers.md. Jason approved $10 Gemini spend cap 21:44 WAT. Paid-tier status of Gemini key still unconfirmed.
- Deadline: Tue 15 Dec 2026 04:30 WAT (09:00 IST)
