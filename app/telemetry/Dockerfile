FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY telemetry ./telemetry

# pip creates the installed trees as root; the runtime user must be able to read them.
RUN chmod -R a+rX /usr/local/lib/python3.12/site-packages

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin telemetry

USER telemetry

# Exercise the production interpreter and dependency permissions as the runtime user.
RUN python -c "from fastapi import FastAPI; from dateutil.relativedelta import relativedelta; from telemetry.detect import SeriesStats; s = SeriesStats(); [s.update(x) for x in (1.0, 2.0, 3.0)]; assert s.count == 3"

ENTRYPOINT ["python", "-m"]
CMD ["telemetry.worker"]
