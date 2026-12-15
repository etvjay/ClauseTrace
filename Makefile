# ClauseTrace — Prove It: HydraDB Hackathon
# All eval targets are resume-safe: ingestion skips done contracts,
# retrievals are cached, answers checkpoint per prediction.
PY := .venv-sg/bin/python
RUN := PYTHONPATH=src $(PY) -m clausetrace.run_eval

.PHONY: setup infra-up infra-down smoke test eval-dev eval eval-replay demo report

setup:
	python3 -m venv .venv-sg
	.venv-sg/bin/pip install --upgrade pip
	.venv-sg/bin/pip install -e .

infra-up:
	@if curl -fsS http://127.0.0.1:9090/readyz >/dev/null 2>&1; then \
		echo "HydraDB already up (readyz OK)"; \
	else \
		mkdir -p artifacts/verification; \
		nohup bash infra/run_hydradb.sh > artifacts/verification/hydradb.log 2>&1 & \
		echo "starting HydraDB (pid $$!), waiting for readyz..."; \
		for i in $$(seq 1 60); do \
			if curl -fsS http://127.0.0.1:9090/readyz >/dev/null 2>&1; then \
				echo "HydraDB ready (Bolt 127.0.0.1:7687)"; exit 0; \
			fi; sleep 1; \
		done; \
		echo "HydraDB did not become ready in 60s; see artifacts/verification/hydradb.log"; exit 1; \
	fi

infra-down:
	pkill graph-node || true
	@echo "HydraDB stopped (graph data persists in .hydradb/store)"

smoke:
	PYTHONPATH=src $(PY) -m clausetrace.graph_arm

test:
	PYTHONPATH=src $(PY) -m unittest discover -s tests -v

# Dev split: tuning loop. Ingest -> retrieve (vector, graph, ablation)
# -> answer (vector, graph) -> finalize. Re-running resumes from checkpoints.
eval-dev:
	$(RUN) ingest --split dev
	$(RUN) retrieve --split dev --arm vector
	$(RUN) retrieve --split dev --arm graph
	$(RUN) retrieve --split dev --arm graph_no_traversal
	$(RUN) answer --split dev --arm vector --run dev1
	$(RUN) answer --split dev --arm graph --run dev1
	$(RUN) finalize --split dev --arms vector,graph --run dev1

# Frozen official test split, both arms. Run once config is frozen.
eval:
	$(RUN) ingest --split test
	$(RUN) retrieve --split test --arm vector
	$(RUN) retrieve --split test --arm graph
	$(RUN) answer --split test --arm vector --run test1
	$(RUN) answer --split test --arm graph --run test1
	$(RUN) finalize --split test --arms vector,graph --run test1

# Recompute metrics from saved test predictions. No provider calls.
eval-replay:
	PYTHONPATH=src $(PY) -m clausetrace.evaluate --split test \
		--predictions artifacts/eval/test1/predictions.vector.jsonl \
		--out artifacts/eval/test1/replay.vector.json
	PYTHONPATH=src $(PY) -m clausetrace.evaluate --split test \
		--predictions artifacts/eval/test1/predictions.graph.jsonl \
		--out artifacts/eval/test1/replay.graph.json

demo:
	PYTHONPATH=src $(PY) scripts/make_demo_data.py --split test --run test1
	python3 -m http.server 8000 -d demo

report:
	PYTHONPATH=src $(PY) scripts/make_report.py

demo-live: ## live ask-your-NDA web app on http://127.0.0.1:8000
	PYTHONPATH=src .venv-sg/bin/python -m clausetrace.web --port 8000
