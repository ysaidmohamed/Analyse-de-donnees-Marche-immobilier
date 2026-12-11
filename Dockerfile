FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY dbt_project.yml profiles.yml ./
COPY models ./models
COPY macros ./macros
COPY dashboards ./dashboards

RUN pip install --upgrade pip && pip install ".[dev]"

EXPOSE 8501 3000
CMD ["streamlit", "run", "dashboards/app.py", "--server.address=0.0.0.0"]
