-- MySQL 8.0.16+ / InnoDB. Run in the selected application database, using UTC.
CREATE TABLE IF NOT EXISTS processes (
  id VARCHAR(32) PRIMARY KEY,
  host_id VARCHAR(255) NOT NULL,
  pid BIGINT UNSIGNED NOT NULL CHECK (pid > 0),
  creation_time DOUBLE NOT NULL,
  exe TEXT, python_version VARCHAR(64), label VARCHAR(80),
  UNIQUE KEY process_identity (host_id, pid, creation_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS sessions (
  id VARCHAR(32) PRIMARY KEY,
  process_id VARCHAR(32),
  pid BIGINT UNSIGNED,
  provider ENUM('tachyon','demo','pyspy') NOT NULL,
  synthetic BOOLEAN NOT NULL,
  mode ENUM('async','async_all','threads','cpu') NOT NULL,
  sampling_rate_hz INT NOT NULL CHECK (sampling_rate_hz BETWEEN 100 AND 5000),
  duration_seconds INT NOT NULL CHECK (duration_seconds BETWEEN 1 AND 60),
  max_session_seconds INT NOT NULL CHECK (max_session_seconds BETWEEN 2 AND 3600),
  blocker_threshold_ms DOUBLE NOT NULL CHECK (blocker_threshold_ms BETWEEN 1 AND 5000),
  status ENUM('created','validating','running','stopping','completed','failed') NOT NULL,
  failure_code VARCHAR(80), failure_reason TEXT,
  created_at DATETIME(6) NOT NULL, started_at DATETIME(6), ended_at DATETIME(6),
  label VARCHAR(80), scenario VARCHAR(32),
  FOREIGN KEY (process_id) REFERENCES processes(id),
  CHECK ((provider='demo' AND synthetic=1 AND process_id IS NULL AND pid IS NULL)
      OR (provider<>'demo' AND synthetic=0 AND process_id IS NOT NULL AND pid IS NOT NULL)),
  INDEX sessions_status (status,created_at),
  INDEX sessions_time (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS health_targets (
  id VARCHAR(32) PRIMARY KEY,
  pid BIGINT UNSIGNED NOT NULL CHECK (pid > 0),
  creation_time DOUBLE NOT NULL,
  url VARCHAR(2048) NOT NULL,
  interval_seconds DOUBLE NOT NULL CHECK (interval_seconds BETWEEN 0.5 AND 300),
  timeout_ms INT NOT NULL CHECK (timeout_ms BETWEEN 50 AND 10000),
  failure_threshold INT NOT NULL CHECK (failure_threshold BETWEEN 1 AND 20),
  cooldown_seconds INT NOT NULL CHECK (cooldown_seconds BETWEEN 5 AND 3600),
  created_at DATETIME(6) NOT NULL,
  INDEX health_identity (pid,creation_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Change events can be retried by the future connection service.
CREATE TABLE IF NOT EXISTS history_outbox (
  id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  session_id VARCHAR(32) NOT NULL,
  payload JSON NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  delivered_at DATETIME(6),
  INDEX pending_delivery (delivered_at,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
