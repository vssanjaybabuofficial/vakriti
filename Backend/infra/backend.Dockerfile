# Vakriti backend image: used for vakriti-api, vakriti-worker and the vakriti-migrate Cloud Run Job.
# Build context: the repo root (deploy.sh stages a clean copy).
#   docker build -f Backend/infra/backend.Dockerfile -t vakriti-backend .
# The web app is NOT baked in any more: it is served by Firebase Hosting (see firebase.json at the repo root).
# No secrets are baked in: at runtime the app reads Secret Manager (VAKRITI_SECRETS_BACKEND=gcp).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PATH="/app/Backend/.venv/bin:${PATH}"

# Keep uv at least as new as the uv that wrote uv.lock (0.13, lock revision 5) so `uv sync --frozen` reads it.
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
WORKDIR /app/Backend

# Dependencies first (cached layer), exactly as locked.
COPY Backend/pyproject.toml Backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Chromium for the draft-only portal agent (worker). Installed as root, readable by everyone.
# Playwright's bundled Node needs libatomic1 just to start, before --with-deps can install the browser's libraries;
# the slim base image doesn't ship it.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/* \
    && playwright install --with-deps chromium && chmod -R a+rX /ms-playwright

COPY Backend/app ./app
COPY Backend/src ./src
COPY Backend/alembic.ini ./alembic.ini
COPY Backend/migrations ./migrations
COPY Backend/infra/migrate.py Backend/infra/create_admin.py ./infra/

# Run as a non-root user.
RUN useradd --create-home --uid 10001 vakriti && mkdir -p /app/Backend/vault && chown vakriti /app/Backend/vault
USER vakriti

EXPOSE 8080
# vakriti-api uses this default. vakriti-worker and the migrate job override the command in deploy.sh.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--ws-ping-interval", "20", "--proxy-headers", "--forwarded-allow-ips", "*"]
