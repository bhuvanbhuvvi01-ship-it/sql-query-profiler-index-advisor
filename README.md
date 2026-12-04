# QueryLens: SQL Query Profiler & Index Advisor

**Find out why a PostgreSQL query is slow, and get index recommendations that have been tested.** QueryLens runs `EXPLAIN (ANALYZE, BUFFERS)` safely, draws the execution plan as a heat-mapped tree, flags the problems, and then *tests* candidate indexes: it builds each one inside a transaction, re-plans the query, measures the difference, and rolls back. Every recommendation comes with PostgreSQL's own before/after numbers.

![CI](https://github.com/bhuvanbhuvvi01-ship-it/sql-query-profiler-index-advisor/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2-D71F00?logo=sqlalchemy&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-4-06B6D4?logo=tailwindcss&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)
![mypy](https://img.shields.io/badge/mypy-strict-2A6DB2)
![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

![Analysis with plan tree, findings and a verified index recommendation](docs/screenshots/analysis.png)

On the included demo database, QueryLens finds that `SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC LIMIT 20` scans all 300,000 rows. It then proves that `CREATE INDEX … ON orders (customer_id, created_at)` cuts the planner cost from **5,706 to 28** and the measured runtime from **17 ms to 0.09 ms**.

---

## Features

- **Safe profiling:**
  - Queries are parsed with [sqlglot](https://github.com/tobymao/sqlglot), and only a single read-only `SELECT` is accepted.
  - Rejected: DML and DDL, data-modifying CTEs, `SELECT INTO`, `FOR UPDATE`, multiple statements, and dangerous functions such as `pg_sleep`, `pg_terminate_backend`, `pg_read_file` and `dblink`.
  - Execution happens in a `READ ONLY` transaction with `statement_timeout` and `lock_timeout`, and is always rolled back.
- **Visual plan tree:**
  - Collapsible nodes, heat-mapped by each node's share of **exclusive (self) runtime**, or of cost in EXPLAIN-only mode.
  - Loops, estimated vs actual rows, filters, index and join conditions, sort methods, and buffer hits/reads.
- **Automatic findings:**
  - Full scans of large tables that throw away most rows.
  - Row estimates off by 10× or more.
  - Sorts that spill to disk, and hash joins split into batches.
  - Sequential scans repeated inside nested loops.
  - Click a finding to jump to its node.
- **What-if index advisor:**
  - Builds B-tree candidates from the query's predicates: equality columns first, then a range column, then ORDER BY.
  - Considers only tables the plan reads sequentially, and skips anything an existing index already covers.
  - Each candidate is **really built** inside a savepoint, the query is re-planned (and re-executed in ANALYZE mode), and the index is rolled back.
  - A recommendation is shown only if the planner actually uses the index and cost drops by at least 10%.
  - Output is copy-paste `CREATE INDEX CONCURRENTLY` DDL, the index size, and cost and runtime before → after.
- **Slow-query log analyzer:**
  - Paste or upload `log_min_duration_statement` output in any `log_line_prefix`.
  - Handles multi-line statements and extended-protocol `execute`; skips `parse`/`bind` lines.
  - Statements are fingerprinted (literals → `?`, `IN` lists collapsed) and ranked by total time, with calls, mean, p95 and max.
  - One click profiles the slowest concrete example of a pattern.
- **Schema & index health:** table sizes, row estimates, sequential vs index scan ratios, last ANALYZE, and **never-used indexes**.
- **Multi-database:**
  - Admins register any PostgreSQL connection. It's tested before saving, **encrypted at rest with Fernet**, and never returned by the API (only `host:port/db`).
- **Production basics:**
  - JWT sessions in an httpOnly cookie, with Bearer tokens also accepted.
  - RBAC with three roles: `ADMIN`, `ANALYST` and `VIEWER`.
  - Redis-backed rate limits: global, a stricter one on the analyze endpoint, and brute-force protection on login.
  - Pydantic validation and structured JSON errors.
  - Strict mypy and Ruff.
  - Dark and light themes, skeletons, empty states and toasts.

| Slow-query log, ranked by pattern | Schema & index health |
| --- | --- |
| ![Slow log](docs/screenshots/slow-log.png) | ![Schema](docs/screenshots/schema.png) |

## Architecture

```mermaid
flowchart LR
    U((Engineer)) --> WEB["Next.js app<br/>plan tree · findings · advice"]
    WEB -->|"/api/* (same-origin proxy)"| API["FastAPI<br/>JWT + RBAC · rate limits"]
    API --> META[("QueryLens DB<br/>users · encrypted DSNs<br/>analyses · slow logs")]
    API --> RD[("Redis<br/>rate limits")]

    subgraph Profiling["Profiling pipeline"]
        direction TB
        G["sql_guard<br/>sqlglot: one read-only SELECT"] --> P["plan.profile<br/>EXPLAIN (ANALYZE, BUFFERS)<br/>READ ONLY txn → ROLLBACK"]
        P --> F["findings<br/>scans · estimates · spills"]
        P --> A["advisor<br/>predicates → candidates"]
        A --> W["what-if<br/>SAVEPOINT · CREATE INDEX<br/>re-EXPLAIN · ROLLBACK"]
    end

    API --> G
    P <--> T[("Target PostgreSQL<br/>(staging / replica copy)")]
    W <--> T
```

### What-if verification

```mermaid
sequenceDiagram
    participant API as QueryLens API
    participant DB as Target PostgreSQL
    API->>DB: BEGIN READ ONLY · EXPLAIN (ANALYZE, BUFFERS) query
    DB-->>API: plan JSON (cost 5706, 17.9 ms)
    API->>DB: ROLLBACK
    Note over API: candidates from predicates,<br/>minus existing indexes
    API->>DB: BEGIN
    loop each candidate
        API->>DB: SAVEPOINT whatif
        API->>DB: CREATE INDEX idx_orders_customer_id_created_at …
        API->>DB: EXPLAIN (ANALYZE) query
        DB-->>API: new plan (uses index? cost 27.75, 0.09 ms)
        API->>DB: ROLLBACK TO SAVEPOINT whatif
    end
    API->>DB: ROLLBACK
```

### Design decisions

- **Measured, not guessed.** Index advisors that rely on heuristics recommend indexes the planner then ignores. Building the index for real inside a rolled-back transaction means the recommendation is exactly what PostgreSQL would do. The trade-off: a build takes a `SHARE` lock that blocks writes to that table for its duration (bounded by `lock_timeout` and `WHATIF_TIMEOUT_MS`). That's why QueryLens is meant for **staging or a production copy**. With the [`hypopg`](https://github.com/HypoPG/hypopg) extension, the same loop could use hypothetical indexes instead; the advisor is structured to swap that in.
- **Defence in depth on safety.** The static check (sqlglot AST, function denylist) catches intent, the `READ ONLY` transaction catches anything that slips past, `statement_timeout` bounds the runtime, and every transaction is rolled back. A test proves the target schema is unchanged after an analysis.
- **Exclusive time, not inclusive.** PostgreSQL reports cumulative time per node. QueryLens subtracts the children's time (multiplied by loops) so the heat map points at the node doing the work.
- **EXPLAIN-only mode uses table statistics.** Without execution there are no "rows removed" counts, so full-scan severity uses `pg_class.reltuples` against the planner's output estimate.
- **Secrets stay server-side.** Connection strings are Fernet-encrypted with `ENCRYPTION_KEY`, are never serialised in responses, and can only be added by admins.

## Tech stack

| Layer | Choice |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, psycopg 3, sqlglot, PyJWT, bcrypt, cryptography (Fernet), redis-py |
| Web | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, next-themes, sonner, lucide-react |
| Data | PostgreSQL 16 for the app database and targets; Redis 7 for rate limiting |
| Quality | Ruff (lint + format), mypy `--strict`, pytest (43 tests against real PostgreSQL), Vitest, ESLint |
| Delivery | Multi-stage Dockerfiles (non-root), Docker Compose, GitHub Actions |

## Quickstart

### Option A: Docker Compose

```bash
git clone https://github.com/bhuvanbhuvvi01-ship-it/sql-query-profiler-index-advisor.git
cd sql-query-profiler-index-advisor
cp .env.example .env
# Set JWT_SECRET (openssl rand -hex 32), POSTGRES_PASSWORD, SEED_PASSWORD and
# ENCRYPTION_KEY: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

docker compose up --build -d
docker compose --profile seed run --rm seed   # demo shop (1.25M rows) + sample analyses
```

Open http://localhost:3000 and sign in as `admin@querylens.dev`, `analyst@querylens.dev` or `viewer@querylens.dev` with your `SEED_PASSWORD`. The API docs are at http://localhost:4000/api/docs.

### Option B: Run locally

Requires Python 3.12+, Node.js 22+, PostgreSQL 16 and Redis 7.

```bash
cp .env.example .env              # point DATABASE_URL / DEMO_TARGET_DATABASE_URL / REDIS_URL at your instances
createdb querylens && createdb shop_demo
make install migrate seed
make dev-api                      # http://localhost:4000
make dev-web                      # http://localhost:3000
```

### Profile your own database

As an admin, open **Databases → Add database** and paste a connection string for a staging or replica database. The connection is tested and then stored encrypted. To use the slow-log analyzer, set `log_min_duration_statement = 200` (ms) in `postgresql.conf`, then upload the server log on **Slow-query logs**.

## Testing & quality

```bash
make lint        # ruff check + ruff format --check · eslint
make typecheck   # mypy --strict (app + tests) · tsc
make test        # pytest (43, real PostgreSQL + Redis) · vitest
make build       # next build
```

The pytest suite builds a demo shop database and checks:

- The SQL guard: 18 accept and reject cases, including writable CTEs and `SELECT INTO`.
- Fingerprinting, slow-log parsing and aggregation (multi-line, extended protocol, p95), and predicate extraction with aliases.
- An end-to-end analysis that must report the full scan, recommend `(customer_id, created_at)` with more than 50% improvement, and **leave the target's indexes unchanged**.
- EXPLAIN-only mode, statement timeouts, query errors mapped to `422`, and RBAC on every route.
- Encrypted DSNs that never leak, rate limiting, history search and pagination, and dashboard stats.

## API reference

Interactive OpenAPI docs are served at `/api/docs`. All routes are under `/api`, authenticated by the session cookie or `Authorization: Bearer <jwt>`. Every error body has the shape `{ "error": { "code", "message", "details?" } }`.

| Method | Path | Min. role | Description |
| --- | --- | --- | --- |
| `POST` | `/auth/register` · `/auth/login` · `/auth/logout` | public | Sessions (the first user becomes `ADMIN`); 10 attempts/min/IP |
| `GET` | `/auth/me` | viewer | Current user |
| `GET` / `PATCH` | `/users` · `/users/{id}/role` | admin | Team and roles (the last admin is protected) |
| `GET` | `/connections` | viewer | Databases (`displayTarget` only; DSNs are never returned) |
| `POST` | `/connections` | admin | `{name, dsn}`: tested, then stored encrypted |
| `POST` | `/connections/{id}/test` | viewer | Connectivity and server version |
| `GET` | `/connections/{id}/schema` | viewer | Tables, sizes, scan stats, indexes, unused indexes |
| `DELETE` | `/connections/{id}` | admin | Remove a database and its analyses |
| `POST` | `/analyses` | analyst | `{connectionId, sql, analyze=true, advise=true}` returns the plan tree, findings and recommendations; `400` for rejected SQL; `422` for `QUERY_ERROR`, `QUERY_TIMEOUT` or `READ_ONLY_VIOLATION` |
| `GET` | `/analyses` | viewer | History: `page`, `pageSize`, `connectionId`, `q` (SQL search) |
| `GET` | `/analyses/{id}` | viewer | Full analysis |
| `DELETE` | `/analyses/{id}` | analyst | Author or admin only |
| `POST` | `/slow-logs` | analyst | `{name, content}` (≤ 10 MB) returns ranked query patterns |
| `GET` | `/slow-logs` · `/slow-logs/{id}` | viewer | Uploaded logs and their patterns |
| `DELETE` | `/slow-logs/{id}` | analyst | Delete a log |
| `GET` | `/stats` | viewer | Dashboard totals, common findings, slowest patterns |
| `GET` | `/health` | public | Checks the app database and Redis |

### Recommendation object

```json
{
  "table": "orders",
  "columns": ["customer_id", "created_at"],
  "reason": "equality filter on customer_id, then sorted by created_at",
  "ddl": "CREATE INDEX CONCURRENTLY idx_orders_customer_id_created_at ON orders (customer_id, created_at);",
  "verified": true,
  "usedByPlanner": true,
  "costBefore": 5706.39,
  "costAfter": 27.75,
  "improvementPct": 99.5,
  "timeBeforeMs": 17.954,
  "timeAfterMs": 0.093,
  "indexBytes": 9437184
}
```

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | **required** | QueryLens' own PostgreSQL database |
| `REDIS_URL` | **required** | Rate limiting (fails open if Redis is down) |
| `JWT_SECRET` | **required** | At least 32 characters; signs session tokens |
| `ENCRYPTION_KEY` | **required** | Fernet key (44 characters) for stored connection strings |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins |
| `DEMO_TARGET_DATABASE_URL` | – | Database the seed fills and registers as "Demo shop" |
| `STATEMENT_TIMEOUT_MS` | `15000` | Maximum runtime of a profiled query |
| `WHATIF_TIMEOUT_MS` | `60000` | Maximum time for what-if index builds |
| `RATE_LIMIT_PER_MINUTE` | `120` | API requests per client per minute |
| `ANALYZE_RATE_LIMIT_PER_MINUTE` | `30` | Analyses per client per minute |
| `MAX_LOG_UPLOAD_BYTES` | `10485760` | Slow-log upload limit |
| `SEED_PASSWORD` | – | Password for the demo users |
| `API_INTERNAL_URL` | `http://localhost:4000` | Where the Next.js proxy forwards `/api/*` |
| `POSTGRES_PASSWORD` | required (compose) | Password for the bundled Postgres container |
| `TEST_DATABASE_URL` / `TEST_TARGET_DATABASE_URL` / `TEST_REDIS_URL` | local defaults | Used and wiped by pytest |

## Project structure

```
apps/
  api/
    app/
      services/sql_guard.py   read-only SELECT validation, normalisation, fingerprints
      services/plan.py        EXPLAIN runner, plan tree, self-time, findings
      services/advisor.py     predicate extraction, candidates, what-if verification
      services/slowlog.py     log parser and aggregation
      services/target.py      safe target connections, schema introspection
      services/analysis.py    profiling orchestration (API + seed)
      routers/                auth, users, connections, analyses, slow-logs, stats
      core/                   settings, DB, security (JWT, bcrypt, Fernet), rate limit, errors
      seed.py                 demo shop (1.25M rows), users, slow log, sample analyses
    alembic/                  migrations
    tests/                    pytest (unit + integration)
  web/
    src/components/plan-tree.tsx   heat-mapped execution plan
    src/app/(app)/                 overview, analyze, history, analysis, slow logs, databases, team
    src/app/api/[...path]/         same-origin proxy to the API
docker-compose.yml            postgres (+ shop_demo), redis, migrate, api, web, seed profile
.github/workflows/ci.yml      API (ruff, mypy, pytest) · web (lint, tsc, vitest, build) · docker
```

## Roadmap ideas

- `hypopg` support for lock-free hypothetical indexes on production
- `pg_stat_statements` import as an alternative to log uploads
- Plan diffing between two analyses of the same fingerprint

## License

[MIT](LICENSE)
