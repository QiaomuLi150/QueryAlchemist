# The consultation application and its offline test suite in a container that runs as a non-root user
# (the embedded PostgreSQL refuses to run as root).
#   docker build -t queryalchemist .
#   docker run --rm -p 8501:8501 queryalchemist          # the application with the scripted demo model, at http://localhost:8501
#   docker run --rm queryalchemist python -m pytest tests -q        # the offline suite (no model, no GPU)
#   docker run --rm queryalchemist python scripts/consultation_smoke.py   # the application as a served process
# A real model: add -e NL2SQL_LLM_URL=... -e NL2SQL_LLM_MODEL=... (an OpenAI-compatible endpoint with strict JSON-schema output).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --create-home --uid 10001 qa

WORKDIR /home/qa/app
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

COPY --chown=qa:qa . .
USER qa
ENV PYTHONPATH=/home/qa/app

EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "app/consultation_app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
