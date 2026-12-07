# Wiremit transfers API.
# Multi-stage build: packages are installed in a "builder" stage, and only the
# finished virtual environment is copied into the small final image.

ARG PYTHON_IMAGE=python:3.13-slim

# ---------------------------------------------------------------- builder: app packages
FROM ${PYTHON_IMAGE} AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install -r requirements.txt

# ---------------------------------------------------------------- dev-builder: + test packages
FROM builder AS dev-builder
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt

# ---------------------------------------------------------------- test: runs pytest
# Used by "docker compose --profile test run --rm tests", never shipped.
FROM ${PYTHON_IMAGE} AS test
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY --from=dev-builder /opt/venv /opt/venv
COPY pyproject.toml schema.sql seed.sql queries.sql ./
COPY app ./app
COPY web ./web
COPY tests ./tests
RUN useradd --system --uid 10001 --no-create-home app
USER 10001
CMD ["pytest", "-v", "-p", "no:cacheprovider"]

# ---------------------------------------------------------------- runtime: the real image (default)
FROM ${PYTHON_IMAGE} AS runtime
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY --from=builder /opt/venv /opt/venv
COPY queries.sql ./
COPY app ./app
COPY web ./web

# Run as an unprivileged user, never as root.
RUN useradd --system --uid 10001 --no-create-home app
USER 10001

EXPOSE 8000

# Docker marks the container unhealthy if /health fails (for example, database down).
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
