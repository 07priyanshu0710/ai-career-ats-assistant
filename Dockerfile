FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt requirements-oci.txt ./
ARG INSTALL_FASTEMBED=false
RUN if [ "$INSTALL_FASTEMBED" = "true" ]; then \
        pip install --no-cache-dir -r requirements-oci.txt; \
    else \
        pip install --no-cache-dir -r requirements.txt; \
    fi

COPY . .

EXPOSE 8000

# Apply pending migrations before serving so fresh deployments start with a schema
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=\"${UVICORN_PROXY_ALLOW_IPS:-127.0.0.1}\""]
