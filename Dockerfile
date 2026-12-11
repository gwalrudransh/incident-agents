# incident-api
FROM python:3.12-slim
RUN pip install --no-cache-dir "uv>=0.11,<0.12"
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY incident_system ./incident_system
COPY runbooks ./runbooks
RUN uv sync --frozen --no-dev
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "--factory", "incident_system.api.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000"]
