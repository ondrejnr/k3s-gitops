FROM python:3.12-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_DEBUG=true
WORKDIR /build
COPY requirements.txt ./
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt
COPY . .
RUN /venv/bin/python manage.py collectstatic --noinput

FROM python:3.12-slim
ARG APP_VERSION=0.1.0
ARG VCS_REF=local
ENV PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=labops_project.settings \
    APP_VERSION=${APP_VERSION} \
    VCS_REF=${VCS_REF}
LABEL org.opencontainers.image.title="LabOps" \
      org.opencontainers.image.version=${APP_VERSION} \
      org.opencontainers.image.revision=${VCS_REF}
WORKDIR /app
COPY --from=build /venv /venv
COPY --from=build --chown=10001:10001 /build /app
COPY --chown=10001:10001 entrypoint.sh /entrypoint.sh
RUN chmod 0555 /entrypoint.sh
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["gunicorn", "labops_project.wsgi:application", "--bind=0.0.0.0:8000", "--workers=2", "--threads=2", "--timeout=30", "--access-logfile=-", "--error-logfile=-"]