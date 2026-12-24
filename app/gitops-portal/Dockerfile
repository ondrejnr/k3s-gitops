FROM python:3.12-alpine
RUN adduser -D -u 65532 portal
WORKDIR /app
COPY portal.py /app/portal.py
COPY static /app/static
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORTAL_LISTEN=0.0.0.0:8080 PORTAL_AUDIT_DB=/data/audit.db
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python", "/app/portal.py"]
