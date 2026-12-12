const MAX_PARTICLES_PER_SECOND = 48;

export function particlesPerSecond(bytesPerSecond: number | undefined): number {
  if (!bytesPerSecond || bytesPerSecond < 1) return 0;
  const decadesAboveHundredBytes = Math.log10(bytesPerSecond) - 2;
  return Math.min(MAX_PARTICLES_PER_SECOND, Math.max(1, decadesAboveHundredBytes * 8));
}

export function travelSeconds(bytesPerSecond: number | undefined): number {
  const decades = Math.log10(Math.max(1, bytesPerSecond ?? 0));
  return Math.max(0.9, 3.2 - decades * 0.3);
}
