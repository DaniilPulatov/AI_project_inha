# Build context = repository root (forecast_service/), so ml/ and simulator/ are included.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY ml ml
COPY simulator simulator
COPY pipelines pipelines
ENV PYTHONPATH=/srv/backend:/srv PYTHONUNBUFFERED=1
WORKDIR /srv/backend
EXPOSE 8000
# migrate, then serve
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
