FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./

# --no-dev keeps pytest (and the dev dependency group) out of the image.
RUN uv sync --frozen --no-cache --no-dev

COPY . /app

CMD ["uv", "run", "fastapi", "run", "/app/main.py", "--host", "0.0.0.0", "--port", "8000"]
