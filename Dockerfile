# Two stages so the runtime image carries the virtualenv but not uv or the build cache.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Resolves from the lockfile alone, so this layer rebuilds only when the lockfile changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY src/ src/
COPY README.md ./
RUN uv sync --frozen --no-dev


FROM python:3.12-slim-bookworm AS runtime

# Runs as a non-root user.
RUN useradd --create-home --uid 10001 policygate

WORKDIR /app

COPY --from=build --chown=policygate:policygate /app/.venv /app/.venv
COPY --chown=policygate:policygate src/ src/
COPY --chown=policygate:policygate scripts/ scripts/
COPY --chown=policygate:policygate policies/ policies/
COPY --chown=policygate:policygate samples/ samples/
COPY --chown=policygate:policygate fixtures/ fixtures/
COPY --chown=policygate:policygate docker-entrypoint.sh ./

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    POLICYGATE_DATABASE=/app/var/policygate.db \
    PORT=8000

RUN mkdir -p /app/var && chown policygate:policygate /app/var
USER policygate

EXPOSE 8000

# Answered offline: the default provider replays recorded responses.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,os,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["./docker-entrypoint.sh"]
