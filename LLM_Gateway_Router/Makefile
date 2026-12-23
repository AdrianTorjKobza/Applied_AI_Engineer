.PHONY: install run run-fake fake-ollama test lint typecheck check demo demo-chaos docker-up docker-down

install:
	pip install -e ".[dev,redis]"

run:
	uvicorn app.main:app --reload --port 8000

fake-ollama:
	uvicorn scripts.fake_ollama:app --port 11434

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

typecheck:
	mypy app

check: lint typecheck test

demo:
	python scripts/demo.py

demo-chaos:
	python scripts/demo.py --chaos

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down
