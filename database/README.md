# Database handoff

Use an empty application database with MySQL 8.0.16+ and a separate history database with PostgreSQL 15+. Both scripts can be run again on the same schema. Future column changes need explicit migrations. The application currently uses SQLite schema version 3 for the local demonstration. No external writes are enabled.

Application reports use a JSON artifact with an `app_` ID and null session and profile references. Each observed method and route has an `endpoint_snapshots` row. Insert these rows and the reports record in one transaction. The HTML view is rendered on demand. The updated PostgreSQL script was applied twice in a new PGlite instance and the snapshot table was queried successfully.

| File | Responsibility |
| --- | --- |
| `mysql.sql` | Processes, session state and limits, watchdog targets and an outbox for history delivery |
| `postgresql.sql` | The `tachyon_history` schema with session metadata, profile windows, alerts, dumps, exports, comparisons, measured load results and audit events |

## Connection API integration

- Keep the existing string identifiers across both engines. Use host, PID and creation time for process identity. MySQL DATETIME values are UTC. Convert them to timezone-aware timestamps for PostgreSQL.
- In the future adapter, update a session and append its complete session snapshot to the MySQL outbox in one transaction. Include host and process metadata. Apply that snapshot in PostgreSQL before writing dependent profile rows. Use the outbox ID as `source_version` and apply only newer versions per session. Mark delivery after commit. There are no cross-engine foreign keys.
- History tables store artifact references. Make compressed files available to the history reader or replace the relative path with a storage key. Validate keys server-side. The local repository writes a gzip JSON file for a profile, plain text for a diagnostic and HTML or JSON for a report. PostgreSQL `stack_json` takes the decoded array. Store the per-window CPU, RSS and thread observations in `metrics`.
- `POST /api/sessions/{id}/load` accepts a completed real session's positive request count, elapsed seconds and p99 in milliseconds. Identical retries are accepted. A conflicting replacement returns HTTP 409. The dashboard uses `GET /api/history` to join the last window per session to these session-wide measurements.
- The external API contract, authentication and retention policy are pending. The outbox, comparison archive and database adapters are schema design only. The local comparison view computes differences on demand.

## Verification

Ran the MySQL script twice on a fresh MySQL Community 8.4.13.1 instance with TCP disabled, inserted a linked process and session, and read back the completed session. Applied the PostgreSQL script twice in an in-memory PGlite instance and inserted the real example session, profile and alerts. A grouped query returned one profile with 1,930 samples and two alerts. Both were disposable tests. No user database was accessed.
