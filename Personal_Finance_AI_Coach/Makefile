.PHONY: install data api ui demo explain test lint format typecheck check eval offline docker-up

install:            ## Install app, UI and dev dependencies (editable)
	pip install -e ".[ui,dev]"

data:               ## Regenerate the synthetic demo dataset
	python scripts/generate_synthetic_data.py

api:                ## Run the FastAPI backend on :8000
	uvicorn finance_coach.main:app --reload --port 8000

offline:            ## Run the backend without Ollama (keyword stub + template advice)
	FC_LLM_PROVIDER=offline uvicorn finance_coach.main:app --reload --port 8000

ui:                 ## Run the Streamlit UI on :8501
	streamlit run ui/app.py

demo:               ## Seed demo data through the API
	curl -s -X POST http://localhost:8000/demo/seed | python -m json.tool

explain:            ## Ask the LLM to explain all open anomalies
	curl -s -X POST http://localhost:8000/anomalies/explain | python -m json.tool

test:
	pytest -q

lint:
	ruff check src tests ui scripts
	ruff format --check src tests ui scripts

format:
	ruff check --fix src tests ui scripts
	ruff format src tests ui scripts

typecheck:
	mypy

check: lint typecheck test

eval:               ## Score Qwen 2.5 categorization on the labeled synthetic set
	python scripts/eval_categorization.py

docker-up:
	docker compose up --build
