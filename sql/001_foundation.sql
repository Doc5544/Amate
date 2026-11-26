-- AMATE Phase 1 foundation schema. All timestamps UTC (timestamptz).
BEGIN;

CREATE TABLE IF NOT EXISTS instruments (
  symbol text PRIMARY KEY, venue text NOT NULL, asset_class text NOT NULL CHECK (asset_class IN ('forex','crypto')),
  tick_size numeric NOT NULL CHECK (tick_size > 0), tick_value numeric NOT NULL CHECK (tick_value > 0),
  min_size numeric NOT NULL, size_step numeric NOT NULL CHECK (size_step > 0), max_size numeric NOT NULL,
  quote_ccy text NOT NULL, base_ccy text NOT NULL, effective_from timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (            -- agent messages AND the job queue
  message_id uuid PRIMARY KEY, source_agent text NOT NULL, destination_agent text NOT NULL,
  task_id text NOT NULL, strategy_id text, strategy_version text, proposal_id text,
  payload jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('pending','claimed','completed','failed','expired','dead_letter')),
  attempts int NOT NULL DEFAULT 0, last_error text, locked_by text,
  run_after timestamptz NOT NULL DEFAULT now(), expires_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_claim_idx ON messages (destination_agent, status, run_after, created_at);

CREATE TABLE IF NOT EXISTS agent_heartbeats (agent text PRIMARY KEY, last_seen timestamptz NOT NULL, info jsonb);

CREATE TABLE IF NOT EXISTS control_state (        -- kill_switch, entries_halted, ...
  key text PRIMARY KEY, value text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO control_state(key,value) VALUES ('kill_switch','false'),('entries_halted','false')
  ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS system_events (
  id bigserial PRIMARY KEY, ts timestamptz NOT NULL DEFAULT now(),
  level text NOT NULL, source text NOT NULL, message text NOT NULL, details jsonb
);

CREATE TABLE IF NOT EXISTS audit_log (            -- append-only, hash-chained (see amate/audit.py)
  id bigserial PRIMARY KEY, ts timestamptz NOT NULL DEFAULT now(), actor text NOT NULL,
  action text NOT NULL, record jsonb NOT NULL, prev_hash text NOT NULL, hash text NOT NULL
);
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_immutable ON audit_log;
CREATE TRIGGER audit_log_immutable BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE IF NOT EXISTS risk_limits (          -- written ONLY by the admin/risk role, never by research
  key text PRIMARY KEY, value numeric NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(), updated_by text NOT NULL
);

COMMIT;

-- Least-privilege roles (run once as superuser; set real passwords via your secret store):
-- CREATE ROLE amate_trading LOGIN PASSWORD '...';   -- trading process: messages, heartbeats, events, control_state(read)
-- CREATE ROLE amate_research LOGIN PASSWORD '...';  -- research worker: NO access to risk_limits, control_state write, orders
-- CREATE ROLE amate_admin LOGIN PASSWORD '...';     -- risk_limits and control_state writes
-- GRANT ... per table as later phases add orders/positions.
