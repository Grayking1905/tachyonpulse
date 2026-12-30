// Mirrors the backend contract (schema_version 1). Fields the backend cannot
// know are nullable; nothing is invented on the client.

// combined = async running tasks and every OS thread, sampled in the same ticks.
export type CaptureMode = "async" | "async_all" | "threads" | "cpu" | "combined";

export interface StackRecord { frames: string[]; samples: number; thread_id: string | null; task: string | null }
export type Confidence = "low" | "medium" | "high";

export interface FlameNode {
  label: string;
  name: string;
  location: string | null;
  value: number; // inclusive samples
  self: number;
  children: FlameNode[];
  hidden?: boolean;
  pruned_nodes?: number;
  total?: number;
}

export interface DiffNode {
  label: string;
  name: string;
  location: string | null;
  value: number; // max(baseline share, current share), always >= 0
  baseline_pct: number;
  current_pct: number;
  delta_pp: number; // signed percentage points
  children: DiffNode[];
}

export interface Hotspot {
  label: string;
  name: string;
  location: string | null;
  self: number;
  inclusive: number;
  self_pct: number;
  inclusive_pct: number;
}

export interface Alert {
  type: "potential_blocker" | "hung_process";
  source: string;
  kind: string | null;
  severity: "info" | "warning" | "critical";
  confidence: Confidence;
  stack: string[];
  observed_samples: number;
  threshold_ms: number;
  estimated_observed_ms: number | null;
  rate_basis: string | null;
  contiguous_duration_proven: boolean;
  evidence: string;
  limitations: string;
}

export interface ThreadSummary {
  thread_id: string;
  samples: number;
  share_pct: number;
  top_leaf: string;
  top_leaf_location: string | null;
  stacks: { frames: string[]; samples: number }[];
}
export interface ThreadsView { available: boolean; threads: ThreadSummary[]; thread_count: number; total_samples: number; note: string }

export interface TaskRow { name: string; samples: number; share_pct: number; top_leaf: string; top_leaf_location: string | null; top_leaf_samples: number }
export interface TasksView { available: boolean; tasks: TaskRow[]; task_count?: number; tree: FlameNode | null; total_samples: number; note: string }

export interface Metrics {
  available: boolean;
  cpu_percent: number | null;
  rss_bytes: number | null;
  num_threads: number | null;
  cpu_basis: string;
  latency_p99_ms: number | null;
  throughput_rps: number | null;
  latency_note: string;
}

export interface SnapshotData {
  profile_id: string;
  session_id: string;
  sequence: number;
  captured_at: string;
  provider: string;
  synthetic: boolean;
  pid: number | null;
  mode: CaptureMode;
  measurement: "wall" | "cpu";
  status: "complete" | "partial" | "empty";
  runtime: string | null;
  duration_seconds: number;
  elapsed_seconds: number | null;
  requested_sampling_rate_hz: number;
  effective_sampling_rate_hz: number | null;
  total_samples: number;
  count_unit: string;
  flamegraph: FlameNode | null;
  /** combined mode: every OS thread from the same ticks as the async stacks */
  thread_flamegraph?: FlameNode | null;
  /** live snapshots only: the window's sampled stacks, merged by call path */
  stacks?: StackRecord[];
  hotspots: Hotspot[];
  threads: ThreadsView;
  tasks: TasksView;
  alerts: Alert[];
  blocker_detection: { available: boolean; reason: string | null; threshold_ms: number };
  metrics?: Metrics;
  diagnostics?: string[];
  refresh_gap_seconds?: number | null;
  dropped_updates?: number;
}

export interface SessionInfo {
  id: string;
  provider: string;
  synthetic: boolean;
  pid: number | null;
  mode: CaptureMode;
  duration_seconds: number;
  sampling_rate_hz: number;
  blocker_threshold_ms: number;
  max_session_seconds: number;
  status: "created" | "validating" | "running" | "stopping" | "completed" | "failed";
  failure_code: string | null;
  failure_reason: string | null;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  label: string | null;
  scenario: string | null;
  sequence: number;
}

export interface SessionCreate {
  max_session_seconds?: number;
  provider: "tachyon" | "demo";
  pid?: number;
  target_create_time?: number;
  mode: CaptureMode;
  duration_seconds: number;
  sampling_rate: string;
  blocker_threshold_ms: number;
  scenario?: "baseline" | "regressed";
  confirm_unverified?: boolean;
  label?: string;
}

export interface ProcessInfo {
  pid: number;
  create_time: number;
  name: string;
  exe: string | null;
  cmdline: string;
  username: string | null;
  python_version: string | null;
  compatible: boolean | null;
  likely_launcher: boolean;
  note: string | null;
}

export interface SamplerRuntime {
  executable: string;
  version: string | null;
  has_profiling_sampling: boolean;
  supports_dump_subcommand: boolean;
  detail: string | null;
  ready: boolean;
}

export interface ProfileMeta {
  id: string;
  session_id: string;
  sequence: number;
  total_samples: number;
  mode: CaptureMode;
  measurement: string;
  synthetic: number;
  captured_at: string;
  pinned?: number;
  name?: string | null;
  pid?: number | null;
  label?: string | null;
  scenario?: string | null;
}

export interface DumpRecord {
  id: string;
  session_id: string | null;
  pid: number;
  reason: string;
  mode: string;
  method: string;
  status: "complete" | "partial" | "failed";
  error_code: string | null;
  error_message: string | null;
  captured_at: string;
  text?: string | null;
}

export interface HealthTarget {
  id: string;
  pid: number;
  url: string;
  interval_seconds: number;
  timeout_ms: number;
  failure_threshold: number;
  cooldown_seconds: number;
  state?: { consecutive_failures: number; healthy: boolean | null; last_error: string | null; last_dump_id: string | null } | null;
}

export interface FunctionDelta {
  label: string; name: string; location: string | null;
  baseline_pct: number; current_pct: number; delta_pp: number;
  baseline_samples: number; current_samples: number;
  baseline_ms_per_s: number; current_ms_per_s: number; delta_ms_per_s: number;
}

export interface DiffResult {
  baseline_profile_id: string;
  current_profile_id: string;
  normalization: string;
  unit: string;
  baseline_total: number;
  current_total: number;
  functions: FunctionDelta[];
  /** functions whose observed self time per second grew by at least regression_threshold_ms_per_s */
  regressions: FunctionDelta[];
  time_basis: "cpu" | "wall";
  time_unit: "ms_per_second";
  regression_threshold_ms_per_s: number;
  paths: { stack: string[]; baseline_samples: number; current_samples: number; baseline_pct: number; current_pct: number; delta_pp: number; status: "added" | "removed" | "changed" }[];
  tree: DiffNode;
}

export interface WsMessage<T = unknown> {
  v: number;
  type: "session_started" | "snapshot" | "alert" | "dump" | "status" | "error" | "heartbeat" | "session_stopped";
  session_id: string;
  sequence: number;
  ts: string;
  data: T;
}
