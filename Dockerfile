# Built by Railway in the cloud only; local development uses `uv run`.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev
COPY app/ app/
COPY static/ static/
# The Railway volume is mounted at /app/data (DB_PATH defaults to data/copperline.db).
RUN mkdir -p data
ENV PATH="/app/.venv/bin:$PATH" PORT=8000
EXPOSE 8000
# --no-proxy-headers: uvicorn never rewrites the client address from forwarding headers. The app
# reads X-Forwarded-For itself, and only from proxies listed in TRUSTED_PROXIES (app/sessions.py).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-proxy-headers"]
