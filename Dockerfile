# Codex Offline – runnable container
FROM python:3.12-slim

WORKDIR /app

# System deps for common agent tasks (optional; slim by default)
RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY backend ./backend
COPY frontend ./frontend
COPY config ./config
COPY docs ./docs

RUN pip install --no-cache-dir -e .

# Non-root
RUN useradd -m -u 1000 codex && mkdir -p /app/workspaces && chown -R codex:codex /app
USER codex

ENV CODEX_API_KEY=ollama
EXPOSE 8080

CMD ["codex-offline", "serve", "--host", "0.0.0.0", "--port", "8080"]
