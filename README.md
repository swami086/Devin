# GitHub Issues + Devin Integration

Foundation: Next.js frontend, FastAPI API server, **Supabase as backend** (database + persistence), and simple auth.

## Structure

- **frontend/** – Next.js 14+ (TypeScript, ESLint, Tailwind CSS)
- **backend/** – Python FastAPI API; all data lives in **Supabase** (issues, scoping_jobs, implementation_jobs, confidence_rules, webhook_events). The backend uses `SUPABASE_URL` and `SUPABASE_KEY` to talk to Supabase.

## Local setup

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
cp .env.example .env
# Edit .env: set BACKEND_AUTH_KEY, SUPABASE_URL, SUPABASE_KEY
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Health: [http://localhost:8000/api/health](http://localhost:8000/api/health)

### 2. Frontend

```bash
cd frontend
cp .env.example .env.local
# Edit .env.local: set NEXT_PUBLIC_BACKEND_URL, NEXT_PUBLIC_BACKEND_AUTH_KEY
npm install
npm run dev
```

App: [http://localhost:3000](http://localhost:3000)

### 3. Supabase (backend database)

The **backend is Supabase**: all persistence (issues, scoping jobs, implementation jobs, confidence rules, webhook events) is stored in your Supabase project. The FastAPI server is an API layer that reads/writes Supabase via `SUPABASE_URL` and `SUPABASE_KEY`.

- Project URL: `https://hlwlsuehcepsesgxwacm.supabase.co`
- Project ID: `hlwlsuehcepsesgxwacm`
- Tables: `issues`, `scoping_jobs`, `implementation_jobs`, `confidence_rules`, `webhook_events`
- Migrations were applied via **Supabase MCP**; schema lives in Supabase dashboard.

**Using Supabase MCP** (Cursor): use these tools where needed:
- **list_migrations** – list applied migrations
- **list_tables** – inspect table schemas and columns
- **apply_migration** – apply DDL (new tables, columns, indexes); use for schema changes
- **execute_sql** – run read queries (avoid DDL here; use apply_migration for that)
- **generate_typescript_types** – regenerate `frontend/lib/database.types.ts` from current schema

## Environment variables

| Variable | Where | Description |
|----------|--------|-------------|
| `BACKEND_AUTH_KEY` | Backend | Shared secret for frontend→backend auth |
| `FRONTEND_URL` | Backend | Allowed CORS origin (e.g. http://localhost:3000) |
| `SUPABASE_URL` | Backend | Supabase project URL (backend database) |
| `SUPABASE_KEY` | Backend | Supabase anon or service key (backend database) |
| `NEXT_PUBLIC_BACKEND_URL` | Frontend | Backend API base URL |
| `NEXT_PUBLIC_BACKEND_AUTH_KEY` | Frontend | Same value as BACKEND_AUTH_KEY |
| `GITHUB_TOKEN` | Backend | GitHub PAT for API (issue fetch, comments); required for sync and webhooks |
| `GITHUB_WEBHOOK_SECRET` | Backend | Secret to verify `X-Hub-Signature-256` on `POST /api/webhooks/github` |
| `DEVIN_API_KEY` | Backend | From [app.devin.ai](https://app.devin.ai) Settings → API Keys. Use **apk_**/apk_user_ (v1) or **cog_** (v3 Service User); v3 keys use v3 API and org_id is auto-fetched |
| `DEVIN_ORG_ID` | Backend | Required for **cog_** keys when v3 Self returns 403. Use the **technical** org ID (UUID or slug), not the org display name. In [app.devin.ai](https://app.devin.ai), open your org, then find the ID in the browser URL (e.g. `.../org/XXXX`) or in Settings → Developer/API |
| `DEVIN_WEBHOOK_SECRET` | Backend | Optional; used to verify `X-Devin-Signature-256` on `POST /api/webhooks/devin` (so Devin can notify when a session finishes and confidence is assigned) |

## Trigger Devin scoping and confidence score

1. **In the app:** Open [http://localhost:3000](http://localhost:3000), sync a repo (e.g. `swami086/Arthi_react_native`), select an issue, then click **Trigger scoping**.
2. **Backend** creates a scoping job, calls the [Devin API](https://docs.devin.ai/api-reference/overview) (v1 `POST /v1/sessions` or v3 `POST /v3beta1/organizations/{org_id}/sessions` when using a **cog_** key) with a prompt that asks Devin to scope the issue and return structured output (`summary`, `steps`, `files_affected`, `risks`).
3. **Devin** runs the session. When it finishes, Devin sends a webhook to your backend `POST /api/webhooks/devin`. Ensure Devin can reach this URL (e.g. ngrok for local: `https://your-ngrok.ngrok.io/api/webhooks/devin`).
4. **Webhook handler** parses `structured_output`, runs the scoring engine over the issue + scoping result, and updates the scoping job with `confidence_score` and `confidence_factors`. If score &lt; `CONFIDENCE_THRESHOLD` (default 0.6), it posts a “request more info” comment on the GitHub issue.

**Trigger via API (same as the button):**

```bash
# Get an issue ID from list (use your BACKEND_AUTH_KEY and backend URL)
curl -s -H "Authorization: Bearer YOUR_BACKEND_AUTH_KEY" \
  "http://localhost:8000/api/issues?repo=owner/repo&limit=1&expand=latest_scoping" | jq '.issues[0].id'

# Trigger scoping for that issue
curl -X POST -H "Authorization: Bearer YOUR_BACKEND_AUTH_KEY" \
  -H "Content-Type: application/json" \
  -d '{"issue_id":"PASTE_UUID_HERE"}' \
  http://localhost:8000/api/scoping/trigger
```

## Railway deployment

- Two services: one for `frontend/`, one for `backend/`.
- Set env vars in Railway dashboard for each service.
- Frontend: build `npm ci && npm run build`, start `npm start`, health check `GET /`.
- Backend: build `pip install -r requirements.txt`, start `uvicorn main:app --host 0.0.0.0 --port $PORT`, health check `GET /api/health`.
- Point `FRONTEND_URL` to the Railway frontend URL and `NEXT_PUBLIC_BACKEND_URL` to the Railway backend URL.

## Code Graph RAG (local)

[code-graph-rag](https://github.com/vitali87/code-graph-rag) is installed in **`code-graph-rag/`** for codebase knowledge-graph RAG (query, index, edit via natural language).

**Prerequisites:** Docker (Memgraph), `uv`. Optional: `cmake` and `ripgrep` for full features; Ollama or API keys for AI.

**Setup:**

1. **Memgraph** (already started): `cd code-graph-rag && docker compose up -d`
2. **Env:** `code-graph-rag/.env` has `TARGET_REPO_PATH=/Users/swami/Documents/Devin`. Uncomment one provider (Ollama, OpenAI, or Google) and set API keys if needed.
3. **Index this repo:**  
   `cd code-graph-rag && uv run cgr start --repo-path /Users/swami/Documents/Devin --update-graph --clean`  
   Then use interactive query: `uv run cgr start --repo-path /Users/swami/Documents/Devin`

**Useful commands (from `code-graph-rag/`):**

- `uv run cgr start --repo-path /Users/swami/Documents/Devin` — interactive RAG CLI
- `uv run cgr start --repo-path /Users/swami/Documents/Devin --update-graph --clean` — (re)build graph
- `uv run graph-code mcp-server` — run the official MCP server (set `TARGET_REPO_PATH` in env)

**MCP:** The Cursor MCP **code-graph-rag** is already configured. To use this workspace with it, point the MCP server’s repo path to `/Users/swami/Documents/Devin` (e.g. in Cursor MCP config: args or env). Memgraph Lab: http://localhost:3001 (port 3001 to avoid conflict with Next.js on 3000).

## Acceptance criteria (Foundation ticket)

- [x] Next.js with TypeScript, ESLint, Tailwind
- [x] FastAPI with modules/, api/, utils/
- [x] Supabase schema: 5 tables + indexes
- [x] Backend auth: validates `BACKEND_AUTH_KEY` in header
- [x] Frontend API client: auth header on all requests
- [x] Health: `GET /` (frontend), `GET /api/health` (backend)
- [x] CORS for frontend origin
- [x] .env.example and Railway config for both services
