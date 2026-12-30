.DEFAULT_GOAL := help

PYTHON ?= python3.12
VENV ?= .venv
VENV_PYTHON = $(VENV)/bin/python
IMAGE ?= template-api-python:local
PORT ?= 8080

.PHONY: help install dev test test-postgres lint format typecheck build docker ci

help:
	@printf '%s\n' 'make install       Create the project virtual environment and install dev dependencies' \
		'make dev           Start the local API' \
		'make test          Run tests without PostgreSQL' \
		'make test-postgres Run PostgreSQL tests against a disposable database' \
		'make lint          Check lint and formatting' \
		'make format        Apply Ruff formatting' \
		'make typecheck     Run strict mypy' \
		'make build         Build package artifacts' \
		'make docker        Build the default local container image' \
		'make ci            Run lint, types, full test suite with coverage, and package build'

$(VENV_PYTHON):
	$(PYTHON) -m venv "$(VENV)"

install: $(VENV_PYTHON)
	"$(VENV_PYTHON)" -m pip install -e '.[dev]'

dev:
	"$(VENV_PYTHON)" -m uvicorn app.main:create_app --factory --no-access-log --reload --port $(PORT)

test:
	"$(VENV_PYTHON)" -m pytest -m "not postgres"

test-postgres:
	"$(VENV_PYTHON)" scripts/test_postgres.py

lint:
	"$(VENV_PYTHON)" -m ruff check .
	"$(VENV_PYTHON)" -m ruff format --check .

format:
	"$(VENV_PYTHON)" -m ruff format .

typecheck:
	"$(VENV_PYTHON)" -m mypy

build:
	"$(VENV_PYTHON)" -m build

docker:
	docker build -t "$(IMAGE)" .

ci: lint typecheck
	"$(VENV_PYTHON)" scripts/test_postgres.py --all --cov --cov-report=term-missing --cov-report=xml
	"$(VENV_PYTHON)" -m build
