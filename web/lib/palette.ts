export const PALETTE = {
  night: "#070B18",
  deep: "#0E1530",
  line: "#1E2A4F",
  mist: "#C9D3F2",
  dim: "#6F7BA6",
  aurora: "#9B7BFF",
  ember: "#FFB547",
  signal: "#3EE6FF",
  signalSoft: "#9FF3FF",
  jade: "#4FE0B0",
  jadeSoft: "#B0F5DE",
  rose: "#FF5C8A",
} as const;

export const PALETTE_CSS_VARIABLES = Object.fromEntries(
  Object.entries(PALETTE).map(([name, hex]) => [`--${name}`, hex]),
);

export function withAlpha(hex: string, alpha: number): string {
  const channel = (start: number) => parseInt(hex.slice(start, start + 2), 16);
  return `rgba(${channel(1)}, ${channel(3)}, ${channel(5)}, ${alpha})`;
}
