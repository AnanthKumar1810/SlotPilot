-- Optional one-time provisioning after migration 0004, run as the database owner
-- with CREATEROLE in an isolated installation. An existing role aborts the script.
-- Assign each non-owner login just one group, keeping migrations and seeding separate.
BEGIN;
CREATE ROLE slotpilot_api NOLOGIN;
CREATE ROLE slotpilot_reader NOLOGIN;
CREATE ROLE slotpilot_agent NOLOGIN;
GRANT USAGE ON SCHEMA public TO slotpilot_api, slotpilot_reader, slotpilot_agent;

-- Neither the reporting nor the agent connection needs calendar write access.
GRANT SELECT (id, organizer_id, title, starts_at, ends_at, cancelled)
    ON public.appointments TO slotpilot_reader;
GRANT SELECT ON public.api_keys TO slotpilot_api, slotpilot_agent;
GRANT SELECT, INSERT, UPDATE ON public.chat_sessions, public.chat_turns TO slotpilot_agent;

-- REST and MCP use the same grants. PostgreSQL requires UPDATE on at least
-- one users column to acquire participant row locks with FOR NO KEY UPDATE.
GRANT SELECT (id), UPDATE (timezone) ON public.users TO slotpilot_api;
GRANT SELECT, INSERT, UPDATE (starts_at, ends_at, cancelled)
    ON public.appointments TO slotpilot_api;
GRANT SELECT, INSERT, DELETE ON public.reservations TO slotpilot_api;
GRANT SELECT, INSERT ON public.receipts TO slotpilot_api;
COMMIT;
