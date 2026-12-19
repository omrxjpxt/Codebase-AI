# Stage 1: Build dependencies
FROM python:3.11-slim as builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

# Stage 2: Hardened Runtime Container
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 tzdata \
    curl \
    nodejs \
    npm \
    && mkdir -p /opt/ts-ast \
    && npm install --no-save --prefix /opt/ts-ast typescript@5 \
    && npm cache clean --force \
    && chmod -R a+rX /opt/ts-ast \
    && rm -rf /var/lib/apt/lists/*

# Security: Create non-privileged system user and group
RUN groupadd -g 10001 appgroup && \
    useradd -u 10001 -g appgroup -s /bin/sh -d /app appuser

# Copy installed python dependencies from builder
COPY --from=builder /root/.local /home/appuser/.local

# Copy application source code
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .

# Create uploads directory and assign ownership to non-root appuser
RUN mkdir -p /app/uploads && \
    chown -R appuser:appgroup /app /home/appuser

# Switch to non-root user
USER appuser

ENV PATH=/home/appuser/.local/bin:$PATH \
    PYTHONUSERBASE=/home/appuser/.local \
    NODE_PATH=/opt/ts-ast/node_modules \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ENVIRONMENT=production

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]
