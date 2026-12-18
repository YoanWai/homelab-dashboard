export const DAY_SECONDS = 86400;

const BYTE_UNITS = ["B", "KiB", "MiB", "GiB", "TiB"];

export function formatBytes(bytes: number): string {
  let value = bytes;
  let unitIndex = 0;
  while (Math.abs(value) >= 1024 && unitIndex < BYTE_UNITS.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const digits = unitIndex === 0 ? 0 : 1;
  return `${value.toFixed(digits)} ${BYTE_UNITS[unitIndex]}`;
}

export function formatBytesPerSecond(bytesPerSecond: number): string {
  return `${formatBytes(bytesPerSecond)}/s`;
}

export function formatTimeTick(seconds: number, spanSeconds: number): string {
  const date = new Date(seconds * 1000);
  const isMidnight = date.getHours() === 0 && date.getMinutes() === 0;
  return spanSeconds > DAY_SECONDS && isMidnight
    ? date.toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

export const formatPercent = (value: number) => `${Math.round(value)}%`;

export const formatCpuShare = (value: number) => (value < 10 ? `${value.toFixed(1)}%` : formatPercent(value));

export const formatCelsius = (value: number) => `${Math.round(value)} °C`;

export const formatLoad = (value: number) => value.toFixed(2);

const plainNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

export const formatPlain = (value: number) => plainNumber.format(value);
