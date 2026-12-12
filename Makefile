# mem_struct — common tasks. `make` with no args runs the full check.
UV ?= uv

.PHONY: all run lint format check test build clean screenshot

all: lint test

run:
	$(UV) run mem-struct

lint:
	$(UV) run ruff check src tests
	$(UV) run ruff format --check src tests

format:
	$(UV) run ruff check --fix src tests
	$(UV) run ruff format src tests

test:
	$(UV) run pytest

check: lint test ## lint + tests (the pre-commit gate)

build: check ## full build gate, then build the wheel/sdist
	$(UV) build

screenshot: ## manual: regenerate docs/screenshot.png for the README
	QT_QPA_PLATFORM=offscreen $(UV) run python tools/screenshot.py

clean:
	rm -rf build dist .pytest_cache .ruff_cache src/*.egg-info
	find . -name __pycache__ -not -path './.venv/*' -exec rm -rf {} +
