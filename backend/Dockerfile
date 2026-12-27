FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10.8 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PATH="/service/.venv/bin:$PATH" HF_HUB_DISABLE_XET=1
WORKDIR /service
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home reader
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-build --no-install-project
COPY app/ app/
RUN python -c "from app.embeddings import embed; assert embed('warmup').shape == (384,)"
ENV HF_HUB_OFFLINE=1
COPY migrations/ migrations/
COPY scripts/ scripts/
COPY seed_urls.txt ./
RUN chown -R reader:reader /service/.models
USER reader
RUN python -c "from app.embeddings import embed; assert embed('offline check').shape == (384,)"
EXPOSE 8787
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8787} --no-access-log"]
