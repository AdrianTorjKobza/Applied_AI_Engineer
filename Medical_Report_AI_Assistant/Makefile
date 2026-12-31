.PHONY: install model api ui test lint format typecheck check eval docker-up docker-down

install:        ## Install app, UI and dev dependencies
	pip install -e ".[ui,dev]"

model:          ## Pull the local model into Ollama
	ollama pull qwen2.5:7b

api:            ## Run the API with auto-reload
	uvicorn app.main:app --reload --port 8000

ui:             ## Run the Streamlit UI
	streamlit run ui/streamlit_app.py

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

format:
	ruff format . && ruff check . --fix

typecheck:
	mypy app

check: lint typecheck test   ## Everything CI runs

eval:           ## Golden-set evaluation against the local model (requires Ollama)
	python -m evals.run_eval

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down
