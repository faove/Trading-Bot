FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_PORT=8787

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates gosu \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 bot \
    && useradd --system --uid 10001 --gid bot --create-home --home-dir /home/bot bot

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY pumpfun_bot ./pumpfun_bot
COPY config.yaml ./config.yaml
COPY data/sample_new_tokens.jsonl ./data/sample_new_tokens.jsonl
COPY docker-entrypoint.sh /docker-entrypoint.sh

RUN mkdir -p /app/data /app/logs \
    && chown -R bot:bot /app \
    && chmod +x /docker-entrypoint.sh

# Entrypoint starts as root to chown bind mounts, then drops to bot via gosu.
USER root

EXPOSE 8787

ENTRYPOINT ["/docker-entrypoint.sh"]
CMD ["python", "-m", "pumpfun_bot"]
