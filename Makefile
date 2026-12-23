.DEFAULT_GOAL := help
.PHONY: help setup lint types test check audit secrets scan infra generate services up down owner key smoke load demo testnet demo-services typescript website film pictures playground data results model monitoring alerts trainer models promote rollback

help: ## Show the commands
	@grep -hE '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 12

setup: ## Install everything needed to work on the code
	uv sync --all-packages
	cd clients/typescript && npm ci --silent
	cd web && npm ci --silent

lint: ## Check style and formatting
	uv run ruff check .
	uv run ruff format --check .

types: ## Check types
	uv run mypy

test: services ## Run the tests
	uv run pytest -q -n auto

check: ## Run lint, types and tests side by side
	@$(MAKE) --no-print-directory -j4 lint types test typescript website

# The one hole we leave out needs a harmful model file, and we never open one. See decision 0016.
audit: ## Look for known security holes in the packages we use
	uv export --quiet --all-packages --no-emit-workspace --format requirements-txt | uv run pip-audit --strict --disable-pip --require-hashes -r /dev/stdin \
	  --ignore-vuln CVE-2026-92786
	cd clients/typescript && npm audit
	cd web && npm audit

secrets: ## Look for leaked secrets in the whole history
	docker run --rm -v "$(CURDIR):/repo:ro" ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f git /repo --redact --no-banner --config /repo/.gitleaks.toml

TERRAFORM = docker run --rm -e TF_DATA_DIR=/tmp/data -v ./infra:/infra:ro -w /infra --entrypoint sh hashicorp/terraform@sha256:6d6999dfef9c3b8c2e2b34bd13cd8c5f856b17565933d505c62add4893891a0f -euc

infra: ## Check the files that describe our server. This creates nothing
	bash -n infra/*.sh
	$(TERRAFORM) "terraform fmt -check -recursive && terraform init -backend=false -lockfile=readonly && terraform validate && terraform test"

scan: ## Look for serious holes in our images that have a fix. Build the images first
	uv run python scripts/scan_images.py

data: ## Collect 30 days of real payments and the benchmarks. Takes about an hour
	uv run python scripts/collect_payments.py --days 30
	uv run python scripts/check_payments.py
	uv run python scripts/download_benchmarks.py

results: ## Work out every published number again
	uv run python scripts/report_payments.py
	uv run python scripts/report_simulator.py
	uv run python scripts/report_benchmarks.py
	uv run python scripts/report_models.py
	uv run python scripts/report_forecast.py
	uv run python scripts/report_money.py
	uv run python scripts/report_learning.py
	uv run python scripts/report_thief.py
	uv run python scripts/report_live_agents.py
	uv run python scripts/make_attack_runs.py
	uv run --with jax==0.12.2 python scripts/try_sequence_model.py

model: ## Train the risk model again. Takes about ten minutes
	uv run python scripts/train_model.py $(VERSION)

generate: ## Rebuild the schemas, the dashboards and the token examples
	uv run python scripts/write_schemas.py
	uv run python scripts/write_dashboards.py
	uv run python scripts/write_token_examples.py

services: ## Start the database and Redis that the tests use
	@docker compose up --detach --wait --quiet-pull postgres redis

up: ## Start everything on this machine
	uv run python -m tillkeeper.service new-keys .local
	docker compose up --detach --wait --build

down: ## Stop everything
	docker compose --profile demo --profile playground --profile monitoring --profile learning down

owner: ## Add an owner called "me" with the example policy
	@printf "Password for ada, at least 12 characters: "; stty -echo; read -r password; stty echo; echo; \
	  (echo "$$password"; cat examples/policy.toml) | \
	  docker compose exec -T api python -m tillkeeper.service create-owner me ada -

key: ## Make a key for the agent "research-bot" of the owner "me"
	@docker compose exec -T api python -m tillkeeper.service create-key me ada research-bot

trainer: ## Train a new risk model every week, in the background
	docker compose --profile learning up --detach --build trainer

models: ## List the risk models, and say if the new one is ready
	@docker compose exec -T api python -m tillkeeper.service models

promote: ## Let a new risk model decide. For example: make promote MODEL=2027-01-04.0300 NAME=ada
	@docker compose exec -T api python -m tillkeeper.service promote "$(MODEL)" "$(NAME)"

rollback: ## Go back to the risk model before. For example: make rollback NAME=ada
	@docker compose exec -T api python -m tillkeeper.service roll-back "$(NAME)"

monitoring: ## Show dashboards on http://localhost:3000
	docker compose --profile monitoring up --detach --quiet-pull prometheus grafana

alerts: ## Test the alerts
	docker run --rm --volume "$(CURDIR)/monitoring:/monitoring:ro" --workdir /monitoring --entrypoint promtool \
	  "$$(docker compose --profile monitoring config --images | grep prometheus)" test rules alerts_test.yaml

smoke: ## Try to pay without a check, on the running service
	uv run python scripts/smoke.py

load: ## Measure how fast the running service answers
	uv run python scripts/load_test.py

demo: export TILLKEEPER_BASE_SEPOLIA_NODE = http://chain:8545
demo: export TILLKEEPER_PAID_CHECKS_FACILITATOR = http://facilitator:8501
demo: demo-services ## Buy things in a demo shop, on a test chain on this machine
	uv run python scripts/buy.py $(BUY)

testnet: export DEMO_FACILITATOR_URL = https://x402.org/facilitator
testnet: export TILLKEEPER_PAID_CHECKS_FACILITATOR = https://x402.org/facilitator
testnet: demo-services ## Buy things on the real test network, with free test money
	uv run python scripts/buy.py --testnet

demo-services:
	uv run python -m tillkeeper.service new-keys .local
	uv run python -m tillkeeper_demo.keys .local
	TILLKEEPER_PAID_CHECKS_WALLET=$$(cat .local/shop.address) docker compose --profile demo up --detach --wait --build

playground: export TILLKEEPER_BASE_SEPOLIA_NODE = http://chain:8545
playground: export TILLKEEPER_PAID_CHECKS_FACILITATOR = http://facilitator:8501
playground: ## Start everything with the website, on http://localhost:3300
	uv run python -m tillkeeper.service new-keys .local
	uv run python -m tillkeeper_demo.keys .local
	TILLKEEPER_PAID_CHECKS_WALLET=$$(cat .local/shop.address) docker compose --profile playground up --detach --wait --build

website: ## Check, build and test the website. It needs Chrome, or CHROMIUM_PATH
	cd web && npm run --silent check && SITE_ADDRESS=https://tillkeeper.example npm run --silent plain && npm run --silent build && npm run --silent test

pictures: ## Draw the icons and the picture that a shared link shows
	cd web && npm run --silent pictures

film: ## Record a real attack on the running demo. It needs an AI model and ffmpeg
	cd web && npm run --silent film

typescript: ## Check and test the TypeScript client
	cd clients/typescript && npm run --silent check && npm run --silent test
