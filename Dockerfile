FROM python:3.13-slim

WORKDIR /app

RUN useradd -m -u 1000 tomcat
COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir -e ".[caldav]" \
    && mkdir -p /data/config /data/.state /data/memories /data/logs \
    && chown -R tomcat:tomcat /app /data

USER tomcat
ENV TOMCAT_HOME=/data \
    PYTHONUNBUFFERED=1

EXPOSE 18790

CMD ["sh", "-c", "tomcat action-server & (while true; do tomcat run; sleep 300; done)"]
