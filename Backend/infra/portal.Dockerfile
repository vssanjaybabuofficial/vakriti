# Demo State e-Services (FICTIONAL demo portal) image, built from Portal/ with its own pyproject.toml + uv.lock.
# Build context: the repo root (deploy.sh stages a clean copy).
#   docker build -f Backend/infra/portal.Dockerfile -t demo-portal .
# No secrets are baked in: Cloud Run injects PORTAL_SESSION_SECRET, PORTAL_CLIENT_SECRET, PORTAL_WEBHOOK_SECRET and
# PORTAL_DATABASE_URL from Secret Manager (see deploy.sh).
# The old Backend/portal-mock is no longer deployed.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/Portal/.venv/bin:${PATH}"

# Keep uv at least as new as the uv that wrote uv.lock (0.13, lock revision 5) so `uv sync --frozen` reads it.
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
WORKDIR /app/Portal

COPY Portal/pyproject.toml Portal/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Cloud adapters (KMS-signed JWTs, uploads in Cloud Storage) need two packages that are optional in the Portal's
# lock file. TODO(portal): add them to Portal/pyproject.toml as a `cloud` extra so they are locked too.
ARG PORTAL_CLOUD_PACKAGES="google-cloud-kms>=3.2 google-cloud-storage>=2.18"
# The ARG is a space-separated list of requirement specifiers, so it is left unquoted on purpose.
# hadolint ignore=SC2086
RUN uv pip install --python /app/Portal/.venv/bin/python ${PORTAL_CLOUD_PACKAGES}

COPY Portal/portal ./portal

RUN useradd --create-home --uid 10001 portal && mkdir -p /app/Portal/uploads /app/Portal/.keys \
    && chown portal /app/Portal/uploads /app/Portal/.keys
USER portal

EXPOSE 8080
CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
