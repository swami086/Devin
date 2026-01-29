-- GitHub issue IDs (global id from API) can exceed PostgreSQL integer range (2^31-1).
-- Use bigint so sync works for all repos (e.g. vercel/next.js, swami086/Arthi_react_native).
ALTER TABLE public.issues
  ALTER COLUMN github_issue_id TYPE bigint USING github_issue_id::bigint;
