FROM python:3.13-slim@sha256:d98cc29d3266e535dd9da1099688d9cb3ca4753813571e071763d17725460962 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_NO_CACHE=1 GUNICORN_CMD_ARGS=--no-control-socket
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.23 && useradd --uid 10001 --create-home app
COPY backend/pyproject.toml backend/uv.lock ./

FROM base AS development
RUN uv sync --frozen
COPY --chown=app:app backend/ ./
ARG VCS_REF=unversioned
LABEL org.opencontainers.image.revision=$VCS_REF
USER app
CMD ["uv", "run", "--no-sync", "gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "/dev/null"]

FROM base AS runtime
ENV DJANGO_SETTINGS_MODULE=config.settings.production
RUN uv sync --frozen --no-dev
COPY --chown=app:app backend/apps ./apps
COPY --chown=app:app backend/config ./config
COPY --chown=app:app backend/manage.py ./manage.py
RUN DJANGO_SETTINGS_MODULE=config.settings.static_assets uv run --no-sync python manage.py collectstatic --noinput --verbosity 0
ARG VCS_REF=unversioned
LABEL org.opencontainers.image.revision=$VCS_REF
USER app
CMD ["uv", "run", "--no-sync", "gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "/dev/null"]
