# kitchen-copilot developer tasks. Run `make help` for the list.
.DEFAULT_GOAL := help
SHELL := /bin/bash
# Backend port. Override if 8000 is taken: make dev KC_PORT=8010
KC_PORT ?= 8000
export KC_PORT
SCENARIO ?= two-steaks
SPEED ?= 1
export KC_BACKEND_URL ?= http://127.0.0.1:$(KC_PORT)

.PHONY: help install install-vision install-tts dev dev-sim dev-backend dev-frontend test test-backend test-frontend test-e2e lint lint-backend lint-frontend typecheck contract contract-check verify-map check-boundaries ci

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install backend (base + dev) and frontend dependencies
	uv sync
	pnpm -C frontend install

# --inexact: adding one optional extra must not uninstall the other.
install-vision: ## Also install computer-vision deps (CPU-only torch, Ultralytics, OpenCV)
	uv sync --inexact --extra vision

install-tts: ## Also install local neural voices (Kokoro-82M on CPU) and download the model (~340 MB)
	uv sync --inexact --extra tts
	uv run python -m backend.tts.download

dev: ## Run backend (:$KC_PORT, default 8000) and frontend (:5173) together
	@trap 'kill 0' EXIT; \
	uv run kitchen-copilot serve --reload & \
	pnpm -C frontend dev

dev-sim: ## Like dev, with simulated steaks: make dev-sim SCENARIO=two-steaks SPEED=10
	KC_VISION=sim KC_SCENARIO=$(SCENARIO) KC_SPEED=$(SPEED) $(MAKE) dev

dev-backend: ## Run only the backend on :$KC_PORT
	uv run kitchen-copilot serve --reload

dev-frontend: ## Run only the frontend dev server on :5173
	pnpm -C frontend dev

test: test-backend test-frontend ## Run all tests

test-backend: ## Python tests (no model/camera)
	uv run pytest -m "not model and not camera"

test-frontend: ## Frontend unit tests
	pnpm -C frontend test

test-e2e: ## Browser tests, including the real backend (first: pnpm -C frontend exec playwright install chromium)
	pnpm -C frontend e2e

lint: lint-backend lint-frontend typecheck ## Lint + type-check everything

lint-backend: ## ruff
	uv run ruff check .
	uv run ruff format --check .

lint-frontend: ## eslint + prettier
	pnpm -C frontend lint

typecheck: ## mypy (shared/core/api/tts) + tsc
	uv run mypy
	pnpm -C frontend typecheck

contract: ## Regenerate JSON Schema + TS types from backend/shared/schemas.py
	uv run python scripts/export_contract.py

contract-check: ## Fail if generated contract artifacts are stale
	uv run python scripts/export_contract.py --check

verify-map: ## Check the ownership map has no overlapping owners
	uv run python scripts/check_boundaries.py --verify-map

check-boundaries: ## Check an agent stayed in its folders: make check-boundaries AGENT=vision
	uv run python scripts/check_boundaries.py --agent $(AGENT)

ci: lint test contract-check verify-map ## Everything CI runs
