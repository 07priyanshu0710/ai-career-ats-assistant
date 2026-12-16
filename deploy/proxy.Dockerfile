# Multi-stage build: compiles React SPA and serves it behind Caddy with API reverse proxy
FROM node:24-slim AS frontend-builder

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund --fetch-retries=5 --maxsockets=5

COPY frontend/ ./
ARG VITE_API_BASE=/api/v1
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run build

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=frontend-builder /frontend/dist /srv
EXPOSE 80 443
