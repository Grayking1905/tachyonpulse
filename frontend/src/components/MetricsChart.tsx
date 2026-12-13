import type { MetricPoint } from "../hooks/useProfiling";

interface Props { points: MetricPoint[]; field: "cpu" | "rss"; label: string; format: (v: number) => string }

/** Minimal SVG sparkline. Missing samples (null) break the line instead of being drawn as zero. */
export function MetricsChart({ points, field, label, format }: Props) {
  const W = 320, H = 70, P = 4;
  const vals = points.map((p) => p[field]);
  const nums = vals.filter((v): v is number => v != null);
  if (nums.length < 2) {
    return <div className="muted small">{label}: collecting data…</div>;
  }
  const min = Math.min(...nums), max = Math.max(...nums);
  const span = max - min || 1;
  const x = (i: number) => P + (i / (vals.length - 1)) * (W - 2 * P);
  const y = (v: number) => H - P - ((v - min) / span) * (H - 2 * P);
  let d = "";
  let pen = false;
  vals.forEach((v, i) => {
    if (v == null) { pen = false; return; }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
    pen = true;
  });
  return (
    <figure style={{ margin: 0 }}>
      <svg className="sparkline" viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img"
           aria-label={`${label}: latest ${format(nums[nums.length - 1])}, range ${format(min)} to ${format(max)}`}>
        <path d={d} />
      </svg>
      <figcaption className="muted small">{label}: {format(nums[nums.length - 1])} (min {format(min)}, max {format(max)})</figcaption>
    </figure>
  );
}
