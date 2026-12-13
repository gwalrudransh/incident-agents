# incident-api
FROM python:3.12-slim
RUN pip install --no-cache-dir "uv>=0.11,<0.12"
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md alembic.ini ./
RUN uv sync --frozen --no-dev --no-install-project
COPY incident_system ./incident_system
COPY runbooks ./runbooks
RUN uv sync --frozen --no-dev
# bake the embedding model into the image so the server never downloads it at runtime
ENV FASTEMBED_CACHE_PATH=/opt/models
RUN uv run --no-sync python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5'); from fastembed.rerank.cross_encoder import TextCrossEncoder; TextCrossEncoder('jinaai/jina-reranker-v1-tiny-en')"
EXPOSE 8000
# migrate, then serve
CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && exec uv run --no-sync uvicorn --factory incident_system.api.app:create_app --host 0.0.0.0 --port 8000"]
