FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY telemetry_api ./telemetry_api

# pip creates the installed trees as root; the runtime user must be able to read them.
RUN chmod -R a+rX /usr/local/lib/python3.12/site-packages

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin telemetry

USER telemetry

# Exercise the production interpreter and dependency permissions as the runtime user.
RUN python -c "from fastapi import FastAPI; from telemetry_api.app import app; assert app.title == 'lab-telemetry-api'"

ENTRYPOINT ["python", "-m"]
CMD ["telemetry_api"]
