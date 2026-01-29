# Confidence Scoring Engine & Devin Scoping

This document describes how the **confidence scoring engine** assigns a score to GitHub issues and how **Devin scoping** works in this application. It is based on the codebase, Supabase schema, and backend flows.

---

## Part 1: Confidence Scoring Engine

### Overview

The confidence scoring engine evaluates how well an issue is specified for implementation. It produces:

- A **confidence score** between 0 and 1 (displayed as 0–100% in the UI).
- **Clarity** and **risk** sub-scores.
- A **rule breakdown** (which rules passed or failed and why).

The score is used to decide whether an issue is ready for implementation or needs more detail (e.g. “request more info” on GitHub).

### Formula

The final confidence score is:

```
confidence_score = (clarity_score + (1.0 - risk_score)) / 2
```

- **clarity_score**: 0.0–1.0. Higher = issue has more clarity (description, acceptance criteria, code refs, etc.).
- **risk_score**: 0.0–1.0. Higher = more risk factors (refactor, multi-file, external deps, no test info).
- **1.0 - risk_score** inverts risk so that less risk contributes to a higher confidence.

So: high clarity and low risk → high confidence; low clarity or high risk → lower confidence.

### Rules and How They Contribute

Rules are stored in Supabase in the **confidence_rules** table. Each rule has:

- **rule_name**: Matches a function in the scoring engine (e.g. `description_length`, `acceptance_criteria`).
- **rule_type**: Either `clarity` or `risk`.
- **weight**: Contribution when the rule “passes” (default 0.25).
- **enabled**: Whether the rule is used.
- **config**: Optional JSON (e.g. `min_length` for description_length).

**Clarity rules** (each can add up to 0.25 to clarity_score):

| Rule name               | What it checks                                                                 | Contribution when passed |
|-------------------------|---------------------------------------------------------------------------------|---------------------------|
| **description_length**  | Issue title + body length &gt; config min_length (default 100 chars)            | +0.25                     |
| **acceptance_criteria** | Presence of “acceptance criteria”, “AC:”, or checklist items `- [ ]` / `[x]`   | +0.25                     |
| **code_references**     | File paths, `src/`, `lib/`, or backtick-wrapped filenames (e.g. `.py`, `.ts`)   | +0.25                     |
| **reproduction_steps**  | For bugs: “steps to reproduce”, “repro steps”, or numbered steps; if not a bug, treated as passed | +0.25                     |

**Risk rules** (each can add up to 0.25 to risk_score):

| Rule name                    | What it checks                                                                 | Contribution when “passed” (risk present) |
|------------------------------|---------------------------------------------------------------------------------|-------------------------------------------|
| **refactor_migration**       | Mentions “refactor”, “migration”, or “migrate”                                  | +0.25 risk                                |
| **multi_file_impact**        | Scoping result has &gt;1 file in `files_affected`, or issue text says “multiple file/component” | +0.25 risk                                |
| **external_dependencies**   | “dependency”, “third party”, “external api”, “api key”, “env var”, “.env”       | +0.25 risk                                |
| **lacks_test_coverage_info**| No mention of “test”, “coverage”, “pytest”, “jest”, etc.                        | +0.25 risk (risk = lack of test info)     |

- **Clarity**: each rule’s **contribution** = weight if the rule “passes” (condition met), else 0. These are summed and capped at 1.0.
- **Risk**: same idea; each rule’s contribution is added to risk_total and capped at 1.0.

So:

- **clarity_score** = min(1.0, sum of clarity rule contributions).
- **risk_score** = min(1.0, sum of risk rule contributions).
- **confidence_score** = (clarity_score + (1.0 - risk_score)) / 2.

### When the Engine Runs

The engine is invoked when a **scoping job** is completed (see “Devin scoping” below):

1. **Poll**: User (or UI auto-poll) calls `POST /scoping/{job_id}/poll`. Backend fetches Devin session; if status is `finished` or `completed`, it parses `structured_output`, then calls `score_issue_from_issue_row(issue, rules, scoping_result=scoping_result)`.
2. **Webhook**: Devin sends a webhook (e.g. `session.completed` / `session.finished`). Backend finds the scoping job by `session_id`, parses `structured_output`, and runs the same scoring with the issue and rules.

Inputs to the engine:

- **Issue**: DB row (title, body, labels) from the **issues** table.
- **Rules**: Rows from **confidence_rules** where `enabled = true`, ordered by rule_type and rule_name.
- **scoping_result**: Parsed Devin structured output (summary, steps, files_affected, risks, etc.). Used by rules that need it (e.g. `multi_file_impact` uses `files_affected`).

Outputs:

- **confidence_score**, **clarity_score**, **risk_score**.
- **rule_results**: List of { rule_name, rule_type, passed, weight, contribution, message } for each rule.

These are stored on the **scoping_jobs** row (`confidence_score`, `confidence_factors`) and optionally used to post a “request more info” comment on GitHub.

### Confidence Threshold

- **CONFIDENCE_THRESHOLD** (default 0.6) is set in backend config.
- If the computed **confidence_score** is **below** this threshold when scoping completes:
  - The scoping job status is set to **needs_refinement** (not `completed`).
  - If GitHub is configured, a “request more info” comment is posted with the rule breakdown (which rules failed).
- If the score is **at or above** the threshold, the job is marked **completed**.

### Supabase: confidence_rules Table

The **confidence_rules** table (public schema) stores the rules used by the engine:

| Column      | Type      | Description                                |
|------------|-----------|--------------------------------------------|
| id         | uuid      | Primary key (default gen_random_uuid())   |
| rule_name  | text      | Unique; must match engine rule name        |
| rule_type  | text      | `clarity` or `risk`                        |
| weight     | float8    | Default 0.25                               |
| enabled    | boolean   | Default true                               |
| config     | jsonb     | Optional (e.g. `{"min_length": 100}`)      |
| created_at | timestamptz | Default now()                            |

If the table is empty, the backend **seeds** it with the eight default rules above (four clarity, four risk) via `seed_confidence_rules_if_empty()`.

### Summary: How a Score Is Assigned

1. **Rules** are loaded from Supabase `confidence_rules` (enabled only).
2. For each rule, **apply_rule** runs the matching function (e.g. `rule_description_length`) with issue body/title, optional config, and optional `scoping_result`.
3. Each rule returns a **RuleResult** (passed, contribution, message). Clarity contributions are summed into **clarity_score**; risk contributions into **risk_score** (both clamped to 1.0).
4. **confidence_score** = (clarity_score + (1.0 - risk_score)) / 2.
5. This score and the rule breakdown are saved on the **scoping_jobs** row and drive UI and “request more info” behavior.

---

## Part 2: Devin Scoping

### What Is Devin?

[Devin](https://devin.ai/) is an AI software engineer agent. In this app, Devin is used to **scope** GitHub issues: it analyzes an issue and produces a structured plan (summary, steps, files affected, risks). The app sends the issue context to Devin, then uses Devin’s **structured output** (and optional webhooks) to update the scoping job and run the confidence engine.

### End-to-End Flow

1. **Trigger**  
   User clicks “Trigger scoping” in the UI for an issue.  
   - Frontend calls `POST /scoping/trigger` with `{ "issue_id": "<uuid>" }`.  
   - Backend creates a **scoping_job** (status `pending`), builds a prompt from the issue (repo, title, description) and a requested **structured output format**, then calls the Devin API to **create a session**.  
   - Devin returns `session_id` and `url`. Backend updates the scoping job with `devin_session_id` and status `in_progress`, and returns the job + URL to the frontend.

2. **Devin runs**  
   Devin works in its own environment. The prompt asks it to fill a JSON-like structure: **summary**, **steps**, **files_affected**, **risks**, and optionally **confidence_score** (0–1).

3. **Completion: Poll or Webhook**  
   When Devin finishes (or expires/blocked):

   - **Webhook (if configured)**  
     Devin sends a POST to `POST /webhooks/devin` with event type (e.g. `session.completed`, `session.finished`) and payload containing `session_id`, `status`/`status_enum`, and **structured_output**.  
     - Backend verifies signature (if `DEVIN_WEBHOOK_SECRET` is set), finds the scoping job by `devin_session_id`, parses **structured_output** into **ParsedScopingOutput**, runs the **confidence engine** (or uses Devin’s confidence if provided and no rules), updates the **scoping_job** (status, scoping_result, confidence_score, confidence_factors, completed_at), and optionally posts “request more info” on GitHub if below threshold.

   - **Poll**  
     UI (or auto-poll every 12s while “Scoping in progress”) calls `POST /scoping/{job_id}/poll`.  
     - Backend uses **get_session(session_id)** to fetch the current Devin session.  
     - If status is `finished`, `completed`, `expired`, or `blocked`, it parses **structured_output** the same way, runs the **confidence engine** (or uses Devin’s score/default), and updates the **scoping_job** the same way as the webhook.

4. **UI**  
   - Issue list and detail get **confidence_score** from the latest completed scoping job (via `expand=latest_scoping` on `GET /api/issues`).  
   - Scoping history and “Scoping results” panel show saved **scoping_result** and **confidence_factors** (rule breakdown).

### Structured Output Format

The prompt asks Devin to produce (and update) a structure like:

```json
{
  "summary": "1-2 sentence scope summary",
  "steps": ["step 1", "step 2", ...],
  "files_affected": ["path/to/file", ...],
  "risks": ["risk 1", ...],
  "confidence_score": 0.0 to 1.0
}
```

Backend parsing (`parse_scoping_output`) accepts:

- **summary**, **steps**, **files_affected**, **risks**: used as **scoping_result** and by the scoring engine (e.g. `multi_file_impact`).
- **confidence_score**, **confidence_factors**: if present and valid (0–1), they can be stored when the app does not run its own engine (e.g. no rules or no issue). Otherwise the app computes score with the confidence engine.

### Scoping Job Lifecycle (Backend + Supabase)

- **scoping_jobs** row is created with status `pending`, then `in_progress` when Devin session is created.
- When Devin completes (webhook or poll):
  - **scoping_result** (jsonb): full parsed output (summary, steps, files_affected, risks, raw).
  - **confidence_score** (float8): from engine or Devin/default.
  - **confidence_factors** (jsonb): rule_results, clarity_score, risk_score.
  - **completed_at** (timestamptz): set when job is marked completed/needs_refinement/failed.
  - **status**: `completed`, `needs_refinement`, or `failed` (and `in_progress` / `pending` before that).

### Supabase: scoping_jobs Table

| Column            | Type      | Description                                  |
|-------------------|-----------|----------------------------------------------|
| id                | uuid      | Primary key                                  |
| issue_id          | uuid      | FK to issues.id                              |
| devin_session_id  | text      | Unique; links to Devin session               |
| status            | text      | pending, in_progress, completed, needs_refinement, failed |
| scoping_result    | jsonb     | Parsed Devin output (summary, steps, etc.)   |
| confidence_score  | float8    | 0–1 from engine or Devin                     |
| confidence_factors| jsonb     | rule_results, clarity_score, risk_score      |
| created_at        | timestamptz | Default now()                             |
| completed_at      | timestamptz | Set when job completes                    |

### Summary: How Devin Scoping Works

1. **Trigger**: Backend creates a scoping job and a Devin session with a prompt that includes the issue and the desired structured output shape.
2. **Devin** runs and (when done) provides **structured_output** (and optionally its own confidence).
3. **Completion** is detected by **webhook** (Devin → `POST /webhooks/devin`) or **poll** (UI/backend → Devin API `get_session` + `POST /scoping/{job_id}/poll`).
4. Backend **parses** structured_output, runs the **confidence engine** (when issue + rules exist), and **persists** scoping_result, confidence_score, and confidence_factors on **scoping_jobs** in Supabase.
5. The **UI** shows status, confidence, and detailed scoping results from this saved data; the issue list confidence comes from the latest completed scoping job for each issue.

---

## Implementation flow (after scoping)

1. **User completes scoping** – Devin finishes; scoping job status becomes `completed` (and confidence is stored).
2. **“Start implementation”** is enabled in the UI when the latest scoping job is `completed` and there is no implementation job yet. User clicks it.
3. **Backend** (`POST /scoping/{job_id}/approve`):
   - Validates scoping job is `completed` and no implementation job exists for it (returns **409** if one already exists).
   - Creates an **implementation_job** in Supabase and starts a Devin implementation session with the scoping summary in the prompt.
   - Returns `implementation_job_id`, Devin session URL, and `status: in_progress`.
4. **UI** shows “Implementation in progress” and the implementation status section; **auto-polls** `POST /implementation/{job_id}/poll` every **12 seconds**.
5. When Devin **finishes or fails**, the poll (or webhook) updates the implementation job with `status: completed` or `failed`, and `pr_url` / `pr_number` if a PR was created. The UI updates and, on completion/failure, refreshes the issue list.
6. **Webhooks** – Devin can send `session.completed` / `session.finished` to `POST /webhooks/devin`; the handler updates the same implementation job. Polling is an extra way to keep the UI in sync.

**Implementation API**: `backend/api/routes/scoping.py` (approve), `GET /implementation/{id}`, `POST /implementation/{id}/poll`; **Supabase**: `implementation_jobs` table.

---

## References

- **Confidence engine**: `backend/modules/scoring/engine.py`, `backend/modules/scoring/rules.py`, `backend/modules/scoring/models.py`
- **Rules DB**: `backend/modules/database/repositories.py` (`list_confidence_rules`, `seed_confidence_rules_if_empty`)
- **Scoping API**: `backend/api/routes/scoping.py` (trigger, poll, get job)
- **Devin webhook**: `backend/api/routes/webhooks.py` (`POST /webhooks/devin`)
- **Devin client & parsing**: `backend/modules/devin/client.py`, `backend/modules/devin/webhooks.py`, `backend/modules/devin/models.py`
- **Supabase**: `confidence_rules`, `scoping_jobs`, and `implementation_jobs` tables (public schema)
