# ClauseTrace — Hackathon Build Pack

This folder is the executable product and research brief for building **ClauseTrace** for the **Prove It: HydraDB Hackathon**.

ClauseTrace is a contract-intelligence workspace that answers questions about an NDA by connecting clauses, obligations, definitions, parties, exceptions, and termination provisions. Each answer must expose the source passages and the graph path used to connect them.

## Read order

1. [`PRODUCT.md`](PRODUCT.md) — what to build and what the user sees.
2. [`OBJECTIVE.md`](OBJECTIVE.md) — the benchmark question and fair experimental protocol.
3. [`GOAL.md`](GOAL.md) — measurable completion conditions and hard acceptance gates.
4. [`MILESTONES.md`](MILESTONES.md) — implementation order and priorities.
5. [`LOOP.md`](LOOP.md) — the verify-and-repair execution loop.
6. [`AGENT_BRIEF.md`](AGENT_BRIEF.md) — one-shot instruction to give the coding agent.

## Non-negotiable product rule

The graph system must use **SelfGraph with HydraDB as its actual graph backend**. A vector index is permitted only for the comparison baseline. Do not silently replace HydraDB with SQLite, Kuzu, Neo4j, an in-memory Python graph, or a hand-written mock graph.

## Sources checked for this brief

- HydraDB repository: <https://github.com/hydra-db/hydradb>
- SelfGraph repository and API overview: <https://github.com/hydra-db/selfgraph>
- SelfGraph README: <https://github.com/hydra-db/selfgraph#readme>
- ContractNLI benchmark: <https://stanfordnlp.github.io/contract-nli/>
- Canonical ContractNLI archive: <https://stanfordnlp.github.io/contract-nli/resources/contract-nli.zip>
- ContractNLI paper: <https://aclanthology.org/2021.findings-emnlp.164/>
- Hackathon listing: <https://luma.com/hlswhrnt>

## Known compatibility facts to verify at implementation time

- The current SelfGraph README documents a `HydraDBStore` backend and states that HydraDB version **0.5.0 or later** is required. Pin the exact tested SelfGraph package version and HydraDB server version in the project lock/config files.
- SelfGraph supports text-to-graph extraction, versioned facts, ontology/schema configuration, and graph retrieval. The agent must inspect the installed version's API and tests before relying on any method signature or return shape.
- ContractNLI documents 17 fixed hypotheses across 607 NDAs, three labels (`Entailment`, `Contradiction`, `NotMentioned`), and evidence spans. Its official distribution is linked from the Stanford page and is released under CC BY 4.0 subject to the stated terms.

This pack is a specification, not evidence that an implementation or benchmark result already exists. Every completion claim must be backed by generated artifacts and passing commands.
