.DEFAULT_GOAL := help
.PHONY: help setup lint types test check audit generate

help: ## Show the commands
	@grep -hE '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 10

setup: ## Install everything needed to work on the code
	uv sync --all-packages

lint: ## Check style and formatting
	uv run ruff check .
	uv run ruff format --check .

types: ## Check types
	uv run mypy

test: ## Run the tests
	uv run pytest -q

check: ## Run lint, types and tests side by side
	@$(MAKE) --no-print-directory -j3 lint types test

audit: ## Look for known security holes in the packages we use
	uv export --quiet --all-packages --no-emit-workspace --format requirements-txt | uv run pip-audit --strict --disable-pip --require-hashes -r /dev/stdin

generate: ## Rebuild the schemas and the token examples
	uv run python scripts/write_schemas.py
	uv run python scripts/write_token_examples.py
