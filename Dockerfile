FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY finance_tracker ./finance_tracker
RUN pip install --no-cache-dir '.[google,web]'

CMD ["finance-worker-loop", "--poll-interval-seconds", "30"]
