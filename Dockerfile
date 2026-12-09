FROM python:3.13-slim

WORKDIR /app

RUN useradd -m -u 1000 onlywhen
COPY pyproject.toml README.md LICENSE ./
COPY onlywhen ./onlywhen

RUN pip install --no-cache-dir -e ".[caldav]" \
    && mkdir -p /data/config /data/.state /data/memories /data/logs \
    && chown -R onlywhen:onlywhen /app /data

USER onlywhen
ENV ONLYWHEN_HOME=/data \
    PYTHONUNBUFFERED=1

EXPOSE 18790

CMD ["sh", "-c", "owhen action-server & (while true; do owhen run; sleep 300; done)"]
