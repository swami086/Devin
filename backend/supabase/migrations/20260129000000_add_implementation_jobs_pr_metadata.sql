-- Add pr_metadata jsonb to implementation_jobs for PR title, state, head_ref from GitHub
ALTER TABLE implementation_jobs
ADD COLUMN IF NOT EXISTS pr_metadata jsonb;

COMMENT ON COLUMN implementation_jobs.pr_metadata IS 'PR details from GitHub: title, state, head_ref';
