FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 \
    ORT_INTRA_OP_NUM_THREADS=2 \
    ORT_INTER_OP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=2

COPY requirements.txt requirements-oci.txt ./
ARG INSTALL_FASTEMBED=false
RUN if [ "$INSTALL_FASTEMBED" = "true" ]; then \
        pip install --no-cache-dir -r requirements-oci.txt; \
    else \
        pip install --no-cache-dir -r requirements.txt; \
    fi

COPY . .

RUN useradd --system --uid 10001 --create-home appuser \
    && mkdir -p /var/cache/fastembed \
    && chown -R appuser:appuser /app /var/cache/fastembed

USER appuser

EXPOSE 8000

# Apply pending migrations before serving so fresh deployments start with a schema
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=\"${UVICORN_PROXY_ALLOW_IPS:-127.0.0.1}\""]
