// Small stroke icon set (16x16 grid), drawn to sit well beside Office-style labels.
const PATHS: Record<string, string> = {
  chart: "M2 2v12h12M5 11V8M9 11V3M13 11V6",
  menu: "M2 4h12M2 8h12M2 12h12",
  down: "M8 2v8m-4-4 4 4 4-4M2 11v3h12v-3",
  upload: "M8 11V2M4 6l4-4 4 4M2 11v3h12v-3",
  home: "M2 8l6-5 6 5M4 7v6h3V9h2v4h3V7",
  pulse: "M1 8h3l2-5 3 10 2-5h4",
  flame: "M8 1c1 3 4 4 4 8a4 4 0 0 1-8 0c0-2 1-3 2-4 0 2 1 2 2 1 0-2-1-3 0-5z",
  tasks: "M3 4h10M3 8h7M3 12h10M12 7l1.5 1.5L12 10",
  threads: "M2 3h12M2 8h12M2 13h12M5 3v10M10 3v10",
  alert: "M8 2l6.5 11.5h-13zM8 6.5v3.5M8 11.5v.5",
  diff: "M4 3v10M12 3v10M4 8h8M9 5l3 3-3 3",
  history: "M8 3a5 5 0 1 1-4.5 2.8M3 2v4h4M8 5v3l2 1.5",
  hung: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 5v3.5l2.5 1.5",
  report: "M4 1.5h5.5L13 5v9.5H4zM9 1.5V5h4M6 8h5M6 11h5",
  settings: "M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M12.6 3.4l-1.4 1.4M4.8 11.2l-1.4 1.4",
  play: "M4 2.5v11l9-5.5z",
  stop: "M3.5 3.5h9v9h-9z",
  save: "M2.5 2.5h9l2 2v9h-11zM5 2.5v4h5v-4M5 13.5v-4h6v4",
  html: "M5.5 4L2 8l3.5 4M10.5 4L14 8l-3.5 4M9 3l-2 10",
  json: "M5 2.5c-1.5 0-2 .7-2 2v2c0 1-.6 1.5-1.5 1.5C2.4 8 3 8.500 3 9.500v2c0 1.300.5 2 2 2M11 2.5c1.500 0 2 .7 2 2v2c0 1 .6 1.500 1.500 1.500-.9 0-1.500.5-1.500 1.500v2c0 1.300-.5 2-2 2",
  dump: "M3 3h10v10H3zM3 6.5h10M6.5 6.5V13",
  sun: "M8 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM8 1v1.500M8 13.500V15M1 8h1.500M13.500 8H15M3 3l1 1M12 12l1 1M13 3l-1 1M4 12l-1 1",
  moon: "M13 9.500A5.500 5.500 0 0 1 6.500 3 5.500 5.500 0 1 0 13 9.500z",
  auto: "M8 2a6 6 0 1 0 0 12zM8 2v12",
  reset: "M3 8a5 5 0 1 0 1.500-3.500M3 2.500v3h3",
  target: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2zM8 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM8 7.500v1",
  search: "M7 2.500a4.500 4.500 0 1 0 0 9 4.500 4.500 0 0 0 0-9zM10.500 10.500L14 14",
};

export function Icon({ name, size = 16 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.3"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={PATHS[name] ?? PATHS.pulse} />
    </svg>
  );
}
