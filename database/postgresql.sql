-- PostgreSQL 15+. Run in the selected history database.
BEGIN;
CREATE SCHEMA IF NOT EXISTS tachyon_history;
SET LOCAL search_path TO tachyon_history;

-- Upsert session snapshots in MySQL outbox order. Reject older versions.
CREATE TABLE IF NOT EXISTS sessions (
  id varchar(32) PRIMARY KEY, source_version bigint NOT NULL,
  process_id varchar(32), pid bigint, host_id text, creation_time double precision,
  provider text NOT NULL, synthetic boolean NOT NULL, mode text NOT NULL,
  sampling_rate_hz integer NOT NULL CHECK (sampling_rate_hz > 0),
  duration_seconds integer NOT NULL CHECK (duration_seconds > 0),
  max_session_seconds integer NOT NULL, blocker_threshold_ms double precision NOT NULL,
  status text NOT NULL, failure_code text, failure_reason text,
  created_at timestamptz NOT NULL, started_at timestamptz, ended_at timestamptz,
  label text, scenario text
);
CREATE INDEX IF NOT EXISTS sessions_time ON sessions(created_at DESC);
CREATE TABLE IF NOT EXISTS profiles (
  id varchar(32) PRIMARY KEY, session_id varchar(32) NOT NULL REFERENCES sessions,
  sequence integer NOT NULL CHECK (sequence > 0),
  total_samples bigint NOT NULL CHECK (total_samples >= 0),
  duration_seconds double precision NOT NULL, measurement text NOT NULL,
  mode text NOT NULL, synthetic boolean NOT NULL, status text NOT NULL,
  captured_at timestamptz NOT NULL, artifact_path text NOT NULL, schema_version integer NOT NULL,
  pinned boolean NOT NULL DEFAULT false, name text,
  metrics jsonb, refresh_gap_seconds double precision,
  UNIQUE(session_id,sequence)
);
CREATE INDEX IF NOT EXISTS saved_profiles ON profiles(captured_at DESC) WHERE pinned;
CREATE TABLE IF NOT EXISTS alerts (
  id varchar(32) PRIMARY KEY, session_id varchar(32) NOT NULL REFERENCES sessions,
  profile_id varchar(32) REFERENCES profiles ON DELETE SET NULL,
  type text NOT NULL, kind text, severity text NOT NULL, confidence text NOT NULL,
  evidence text NOT NULL, stack_json jsonb NOT NULL CHECK (jsonb_typeof(stack_json)='array'),
  observed_samples bigint NOT NULL, estimated_observed_ms double precision,
  threshold_ms double precision NOT NULL, source text NOT NULL, created_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS session_alerts ON alerts(session_id,created_at DESC);
CREATE TABLE IF NOT EXISTS dumps (
  id varchar(32) PRIMARY KEY, session_id varchar(32) REFERENCES sessions,
  pid bigint NOT NULL, creation_time double precision, reason text NOT NULL,
  mode text NOT NULL, method text NOT NULL, status text NOT NULL,
  error_code text, error_message text, captured_at timestamptz NOT NULL, artifact_path text
);
CREATE INDEX IF NOT EXISTS dumps_time ON dumps(captured_at DESC);
CREATE TABLE IF NOT EXISTS reports (
  id varchar(32) PRIMARY KEY, session_id varchar(32) REFERENCES sessions,
  profile_id varchar(32) REFERENCES profiles ON DELETE SET NULL,
  format text NOT NULL CHECK (format IN ('html','json')),
  artifact_path text NOT NULL, created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS diffs (
  id varchar(32) PRIMARY KEY,
  baseline_profile_id varchar(32) NOT NULL REFERENCES profiles ON DELETE CASCADE,
  current_profile_id varchar(32) NOT NULL REFERENCES profiles ON DELETE CASCADE,
  result_path text NOT NULL, created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS load_results (
  session_id varchar(32) PRIMARY KEY REFERENCES sessions,
  requests integer NOT NULL CHECK (requests > 0),
  elapsed_seconds double precision NOT NULL CHECK (elapsed_seconds > 0),
  latency_p99_ms double precision NOT NULL CHECK (latency_p99_ms >= 0),
  recorded_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, ts timestamptz NOT NULL,
  actor text NOT NULL, action text NOT NULL, target text, detail text
);
CREATE INDEX IF NOT EXISTS audit_time ON audit_events(ts DESC);
CREATE TABLE IF NOT EXISTS endpoint_snapshots (
  report_id varchar(32) NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  application text NOT NULL, endpoint text NOT NULL,
  requests integer NOT NULL CHECK (requests > 0),
  p95_ms double precision NOT NULL CHECK (p95_ms >= 0),
  server_errors integer NOT NULL CHECK (server_errors BETWEEN 0 AND requests),
  severity text NOT NULL CHECK (severity IN ('Critical','Review','Normal')),
  anomaly double precision CHECK (anomaly BETWEEN 0 AND 1),
  PRIMARY KEY (report_id,endpoint)
);
COMMIT;
