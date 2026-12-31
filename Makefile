# Riel — repo tooling
# The installed product lives under hermes_plugin/riel/. There is no build
# step and no PATH command: edit the package in place and verify it here.

PKG = hermes_plugin/riel
N ?=

.DEFAULT_GOAL := help
.PHONY: help test lint validate digest bench pycache

help: ## list targets
	@echo "Riel — make targets:"
	@grep -hE '^## ' $(MAKEFILE_LIST) | sed -E 's/^## /  /'

## test: run the full stdlib regression suite
test:
	python3 -m unittest discover -s tests

## lint: byte-compile Python; shellcheck shell scripts when present and installed
lint:
	python3 -m compileall -q scripts $(PKG) tests
	@if command -v shellcheck >/dev/null 2>&1 && ls scripts/*.sh >/dev/null 2>&1; then \
		shellcheck scripts/*.sh; \
	else \
		echo "shellcheck not configured (no scripts/*.sh or shellcheck absent) — skipped"; \
	fi

## validate: static docs consistency checks (v6)
validate:
	python3 -m unittest tests.test_docs_consistency

## digest: alias of validate, kept for muscle memory
digest: validate

## bench: measure engine status latency (use N=200 to set iterations)
bench:
	python3 scripts/bench-engine.py $(N)

## pycache: remove bytecode caches created by lint/test (never touches .riel/)
pycache:
	find . -type d -name __pycache__ -not -path './.git/*' -exec rm -rf {} +
