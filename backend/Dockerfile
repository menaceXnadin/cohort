# Cohort API, set-up commands and backups. Used by deploy/docker-compose.yml.
FROM python:3.13-slim-trixie AS packages
RUN apt-get update && apt-get install -y --no-install-recommends build-essential
COPY requirements.txt .
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.13-slim-trixie
# pg_dump must be as new as the PostgreSQL server (17). libgomp1 is needed by the face engine.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home cohort \
    && install -d -o cohort -g cohort /home/cohort/.insightface /srv/cohort/uploads
COPY --from=packages /venv /venv
WORKDIR /srv/cohort
COPY . .
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER cohort
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
