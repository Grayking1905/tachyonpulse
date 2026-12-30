// Minimal types for the parts of d3-flame-graph 5 that TachyonPulse uses (the package ships none).
declare module "d3-flame-graph" {
  export interface FlameDatum { data: { name: string; value: number }; value: number }

  export interface FlameGraphTooltip {
    text(fn: (d: FlameDatum) => string): FlameGraphTooltip;
  }

  export interface FlameGraph {
    (selection: unknown): void;
    width(px: number): FlameGraph;
    cellHeight(px: number): FlameGraph;
    minFrameSize(px: number): FlameGraph;
    transitionDuration(ms: number): FlameGraph;
    sort(enabled: boolean): FlameGraph;
    selfValue(enabled: boolean): FlameGraph;
    title(text: string): FlameGraph;
    tooltip(tip: FlameGraphTooltip | boolean): FlameGraph;
    setSearchMatch(fn: (d: FlameDatum, term: string) => boolean): FlameGraph;
    search(term: string): void;
    clear(): void;
    resetZoom(): void;
    update(data?: unknown): void;
    destroy(): void;
  }

  export default function flamegraph(): FlameGraph;
  export const tooltip: { defaultFlamegraphTooltip(): FlameGraphTooltip };
}
