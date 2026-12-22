# Setup and Verification

## Prerequisites

- Python 3.12+
- Node.js 20.19+ or 22.12+
- Docker and Docker Compose

## Configuration

Copy `.env.example` to `.env` and replace every placeholder. Important rules:

- `SECRET_KEY` must contain at least 32 characters.
- `POSTGRES_PASSWORD` must contain at least 12 characters (or set `DATABASE_URL`).
- `LLM_PROVIDER` is `openrouter`, `groq`, or `gemini`.
- `EMBEDDING_PROVIDER` is `fastembed`, `openrouter`, or `gemini`.
- `QDRANT_VECTOR_SIZE` must match your embedding model (`384` for default FastEmbed `BAAI/bge-small-en-v1.5`, `768` for `gemini-embedding-001`).
- `MOCK_AI=true` runs deterministic AI paths without provider calls.

Never commit `.env`.

## Local development

Start the data services:

```bash
docker compose up -d db qdrant
```

Install and start the backend:

```bash
python -m venv .venv
source .venv/bin/activate
# Use requirements-oci.txt when keeping EMBEDDING_PROVIDER=fastembed from .env.example
pip install -r requirements-oci.txt
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Start the frontend in another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open:

- frontend: `http://localhost:5173`
- Swagger UI: `http://localhost:8000/docs`
- Qdrant dashboard: `http://localhost:6333/dashboard`

Alternatively, `docker compose up -d` starts the containerized backend as well
(`docker-compose.local.yml` provides a host-network Compose stack for restricted
laptop bridge/NAT environments). Do not run the local and Compose backends
simultaneously on port 8000.

## Verification

```bash
.venv/bin/python3 -m pytest -q
.venv/bin/python3 -m pip check
.venv/bin/python3 -m alembic heads
bash -n deploy/backup.sh deploy/oci-setup.sh
docker compose -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.local.yml config --quiet
cd frontend
npm run build
```

## CI workflow

GitHub Actions ([.github/workflows/ci.yml](../.github/workflows/ci.yml))
runs on every `push` to `main` or `develop` and every `pull_request` into `main`:

- `backend`: `pip check`, `pytest -q`, single `alembic heads` check, shell syntax
  checks, and Compose config validation.
- `frontend`: `npm ci` and `npm run build`.

Protect `main` on GitHub by requiring PRs and both `backend` and `frontend` status
checks before merging from `develop`.

## Always-Free Oracle Cloud + OpenRouter Deployment ($0/month)

For an always-on, zero-cost deployment without Render/Neon sleep timers, use
**Oracle Cloud Always Free** (`VM.Standard.A1.Flex`, Ubuntu 24.04 ARM64) with
`docker-compose.prod.yml`, **FastEmbed** local embeddings, and **OpenRouter `:free` models**.

### 1. Choose your $0/month embedding mode

- **Recommended (`EMBEDDING_PROVIDER=fastembed`, `QDRANT_VECTOR_SIZE=384`)**:
  Runs `BAAI/bge-small-en-v1.5` locally on the OCI ARM64 CPU via ONNX Runtime
  (`0` external API calls for upload indexing or RAG query embedding), saving
  100% of OpenRouter's free daily requests for LLM tasks.
- **Alternative (`EMBEDDING_PROVIDER=openrouter`)**: Uses OpenRouter's
  `/api/v1/embeddings` endpoint (batched up to 50 chunks per call). Set
  `QDRANT_VECTOR_SIZE` to match the chosen embedding model's output dimensions.

### 2. Provision OCI VM and open ports

1. Create a `VM.Standard.A1.Flex` instance (2 OCPUs, 12 GB RAM fits current Always
   Free 1,500 OCPU-hr / 9,000 GB-hr monthly limits; older tenancies may allow up
   to 4 OCPUs / 24 GB RAM; 60 GB boot volume; Canonical Ubuntu 24.04 ARM64).
   - *Tip:* Upgrading your OCI account to Pay-As-You-Go (with a \$1/month Budget
     Alert) avoids the 7-day Always Free idle reclamation policy and reduces "Out
     of host capacity" errors while remaining \$0/month inside free limits.
2. In OCI **VCN → Security Lists → Default Security List**, open ingress TCP
   `80` and `443` (`0.0.0.0/0`), and restrict `22` to your IP. Keep `5432`,
   `6333`, and `8000` closed externally.
3. On the VM, run `./deploy/oci-setup.sh` to configure a 2 GB swapfile, Docker
   Engine + Compose, and Ubuntu `iptables` ingress rules for `80`/`443`. Verify
   with `sudo iptables -L INPUT --line-numbers` that the `ACCEPT` rules appear
   above the `REJECT` rule.

### 3. Configure `.env` and start the stack

1. Copy `.env.example` to `.env`, set `SECRET_KEY` (`openssl rand -hex 32`),
   set `POSTGRES_PASSWORD`, and add your `OPENROUTER_API_KEY`.
2. Point a free DuckDNS subdomain (or your own domain `A` record) to the VM's
   public IP, then set `SITE_ADDRESS=your-domain.duckdns.org` (or `:80` for
   HTTP-only IP testing) and `CORS_ORIGINS=["https://your-domain.duckdns.org"]`.
3. Launch all four containers (`db`, `qdrant`, `backend`, `proxy`):

   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```

   *Upgrading an older root-container deployment:* `backend` now runs as non-root `appuser` (`uid 10001`). If upgrading an existing `fastembed_cache` volume created by an earlier `root` container, run `docker compose -f docker-compose.prod.yml run --rm -u root backend chown -R 10001:10001 /var/cache/fastembed` once.

4. Verify `https://your-domain.duckdns.org/health/dependencies` returns HTTP 200
   with `{"status":"ok","dependencies":{"postgres":"ok","qdrant":"ok"}}`.
5. Schedule `./deploy/backup.sh` via cron (dumps PostgreSQL, downloads the Qdrant
   `.snapshot` archive via `hiring_assistant_backend` without requiring `curl`
   inside Qdrant, deletes the server-side snapshot to save boot disk space, and
   optionally syncs off-host when `RCLONE_REMOTE` is configured) and point a
   5-minute UptimeRobot monitor at `/health/dependencies` if staying on a pure
   Free Tier account.

## Free split-cloud demo deployment (Vercel + Render + Neon + Qdrant Cloud)

This deployment uses Vercel for the SPA, Render for FastAPI, Neon for PostgreSQL,
and Qdrant Cloud for vectors. Use synthetic resumes because every service is on a
free, non-production plan.

### 1. Create Neon PostgreSQL

1. Create a Neon project and database.
2. Open **Connect**, enable the pooled connection, and copy the full connection
   string. Keep its TLS query parameters.
3. Save it for Render as `DATABASE_URL`; never add it to Vercel or source code.

The application converts the URL to SQLAlchemy's `asyncpg` dialect and supplies a
verified TLS context.

### 2. Create Qdrant Cloud

1. Create a free Qdrant Cloud cluster.
2. Copy the cluster HTTPS URL and database API key.
3. Save both values for Render as `QDRANT_URL` and `QDRANT_API_KEY`.

### 3. Deploy the backend on Render

Create a Blueprint from [render.yaml](../render.yaml). Enter these environment
values when Render prompts:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon pooled connection string |
| `QDRANT_URL` | Qdrant cluster HTTPS URL |
| `QDRANT_API_KEY` | Qdrant database API key |
| `GEMINI_API_KEY` | Required for embeddings when using Render's default `EMBEDDING_PROVIDER=gemini` |
| `GROQ_API_KEY` | Required for `render.yaml`'s `LLM_PROVIDER=groq` |
| `CORS_ORIGINS` | JSON list containing the Vercel URL, e.g. `["https://your-app.vercel.app"]` |

`SECRET_KEY` is generated by the Blueprint, and Uvicorn starts with
`--proxy-headers --forwarded-allow-ips="*"` so client IPs are preserved behind
Render's edge proxy.

### 4. Deploy the frontend on Vercel

1. Import the repository into Vercel with **Root Directory** set to `frontend`.
2. Set `VITE_API_BASE` for Production to `https://your-service.onrender.com/api/v1`.
3. Deploy using `frontend/vercel.json`, then copy the final Vercel URL into
   Render's `CORS_ORIGINS`.

### Free-tier behavior & keepalive

- Render free web services sleep after inactivity (first request can take ~1
  minute) and have an ephemeral filesystem and monthly hour cap.
- Neon and Qdrant free clusters can suspend or expire after prolonged inactivity.
- Point UptimeRobot at `/health/dependencies` (wakes Render, PostgreSQL, and
  Qdrant without consuming AI quota) and keep Render's `healthCheckPath` at
  `/health`.

## Operational behavior

- Startup validates secrets, AI keys, and `fastembed` availability. Qdrant
  collection setup is best effort at startup and retried on write paths with
  vector-dimension validation.
- PostgreSQL and Qdrant are separate stores. Upload uses ordered writes and
  best-effort compensation; operators may still need to reconcile after a crash.
- Resume deletion removes Qdrant points first (treating missing collections as a
  clean no-op) so failed cleanup does not leave ownerless vector payloads.
- Multiple workers do not share rate-limit buckets, daily budgets, or LRU cache entries.
- PostgreSQL and Qdrant should remain on private networks in any real deployment.

## Production gaps

Before using real candidate data, add secret management, tested off-box backups,
malware and file-signature checks, retention/deletion policy, audit and request
tracing, Redis-backed shared rate limiting/caching, dependency alerting, and an
evaluated AI quality/fairness baseline.

## Verified baseline

Verified on 2026-12-18: backend unit/integration tests pass, `pip check` found no broken requirements, Alembic sits at single head `d4e5f6a7b8c9`, shell scripts and all Compose configurations validated cleanly, and the Vite production build succeeded.
