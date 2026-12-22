FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app.py ./
COPY agent ./agent
COPY web ./web
RUN useradd --create-home app
USER app
EXPOSE 7860
CMD [".venv/bin/uvicorn", "app:app", "--host", "0.0.0.0", "--port", "7860"]
