FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY telemetry ./telemetry

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin telemetry \
    && mkdir -p /reports \
    && chown telemetry:telemetry /reports

USER telemetry

ENTRYPOINT ["python", "-m"]
CMD ["telemetry.worker"]
