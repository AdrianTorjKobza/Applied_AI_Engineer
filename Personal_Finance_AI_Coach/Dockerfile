FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[ui]"

COPY bank_profiles ./bank_profiles
COPY data/demo ./data/demo
COPY ui ./ui
COPY .streamlit ./.streamlit
COPY scripts ./scripts

EXPOSE 8000 8501
CMD ["uvicorn", "finance_coach.main:app", "--host", "0.0.0.0", "--port", "8000"]
