.PHONY: test seed dev mcp-smoke benchmark
BASE_URL ?= http://127.0.0.1:8787

test:
	npm test
	cd backend && uv run pytest -q

seed:
	cd backend && uv run python -m scripts.seed

dev:
	backend/scripts/dev.sh

mcp-smoke:
	cd backend && uv run python -m scripts.mcp_smoke "$(BASE_URL)"

benchmark:
	cd backend && uv run python -m scripts.benchmark
