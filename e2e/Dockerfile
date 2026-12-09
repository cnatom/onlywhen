# Clean-room Day-0 New User Sandbox for OnlyWhen (zero host pollution)
# Runs a fresh Core + compiled Desktop Web UI on port 18899 with empty DB,
# empty memory, no paired devices, and zero pre-installed CLI engines.

FROM node:22-slim AS web-builder
WORKDIR /app/desktop
COPY desktop/package.json desktop/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY desktop/index.html desktop/pet.html desktop/tsconfig.json desktop/vite.config.ts ./
COPY desktop/src ./src
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ONLYWHEN_HOME=/data/onlywhen-fresh \
    ONLYWHEN_WEB_DIST=/app/web-dist \
    ONLYWHEN_SANDBOX_MODE=1

WORKDIR /app
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple hatchling
COPY pyproject.toml README.md LICENSE ./
COPY onlywhen ./onlywhen
COPY skills ./skills
COPY e2e/seed_veteran.py e2e/entrypoint.sh ./e2e/
COPY --from=web-builder /app/desktop/dist /app/web-dist

RUN chmod +x /app/e2e/entrypoint.sh && pip install --no-cache-dir --no-build-isolation --no-deps . && mkdir -p /data/onlywhen-fresh /data/onlywhen-veteran

EXPOSE 18899
CMD ["/app/e2e/entrypoint.sh"]
