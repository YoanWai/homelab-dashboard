"use client";

import type { ReactNode } from "react";
import { formatBytes, formatBytesPerSecond, formatCelsius, formatLoad, formatPercent } from "@/lib/format";
import { useTweened } from "@/lib/motion";
import { batteryTone, memoryPressureTone, temperatureTone, type Tone } from "@/lib/tones";

export type Readings = {
  cpu?: number;
  load?: number;
  memoryUsed?: number;
  memoryTotal?: number;
  disk?: number;
  diskRead?: number;
  diskWrite?: number;
  temperature?: number;
  battery?: number;
  memoryPressure?: number;
  swap?: number;
};

const RING_RADIUS = 42;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;
const ARC_SWEEP = 0.75;
const WAVE_SURFACE = "M0 0 Q12.5 -4 25 0 T50 0 T75 0 T100 0 T125 0 T150 0 T175 0 T200 0";

function GaugeFigure({
  label,
  value,
  detail,
  colorClass,
  children,
}: {
  label: string;
  value: string;
  detail?: string;
  colorClass: string;
  children: ReactNode;
}) {
  return (
    <figure className="flex min-w-0 flex-col items-center gap-2">
      <div className="relative aspect-square w-full max-w-28 overflow-hidden">
        {children}
        <span className="absolute inset-0 grid place-items-center text-xl font-light text-mist tabular-nums sm:text-2xl">
          {value}
        </span>
      </div>
      <figcaption className="text-center leading-tight">
        <span className={`block text-sm font-medium ${colorClass}`}>{label}</span>
        <span className="block min-h-4 text-xs text-dim tabular-nums">{detail}</span>
      </figcaption>
    </figure>
  );
}

function CpuRing({ cpu, load }: { cpu?: number; load?: number }) {
  const shown = useTweened(cpu);
  const filled = shown === undefined ? 0 : (shown / 100) * RING_LENGTH;
  return (
    <GaugeFigure
      label="CPU"
      value={shown === undefined ? "..." : formatPercent(shown)}
      detail={load === undefined ? undefined : `Load ${formatLoad(load)}`}
      colorClass="text-aurora"
    >
      <svg viewBox="0 0 100 100" className="size-full -rotate-90" aria-hidden>
        <circle cx="50" cy="50" r={RING_RADIUS} className="fill-none stroke-line" strokeWidth="6" />
        <circle
          cx="50"
          cy="50"
          r={RING_RADIUS}
          className="gauge-glow fill-none stroke-aurora"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${RING_LENGTH}`}
        />
      </svg>
    </GaugeFigure>
  );
}

function MemoryFluid({ used, total }: { used?: number; total?: number }) {
  const fraction = used !== undefined && total ? used / total : undefined;
  const shown = useTweened(fraction === undefined ? undefined : fraction * 100);
  const levelY = 92 - ((shown ?? 0) / 100) * 84;
  return (
    <GaugeFigure
      label="Memory"
      value={shown === undefined ? "..." : formatPercent(shown)}
      detail={used === undefined || !total ? undefined : `${formatBytes(used)} of ${formatBytes(total)}`}
      colorClass="text-ember"
    >
      <svg viewBox="0 0 100 100" className="size-full" aria-hidden>
        <defs>
          <clipPath id="memory-vessel">
            <circle cx="50" cy="50" r="42" />
          </clipPath>
          <linearGradient id="memory-liquid" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--ember)" stopOpacity="0.38" />
            <stop offset="1" stopColor="var(--ember)" stopOpacity="0.04" />
          </linearGradient>
        </defs>
        <circle cx="50" cy="50" r="45" className="fill-none stroke-line" strokeWidth="3" />
        <g clipPath="url(#memory-vessel)">
          <g style={{ transform: `translateY(${levelY}px)` }}>
            <g className="fluid-wave">
              <path d={`${WAVE_SURFACE} V120 H0 Z`} fill="url(#memory-liquid)" />
              <path d={WAVE_SURFACE} className="fill-none stroke-ember" strokeWidth="1.5" />
            </g>
          </g>
        </g>
      </svg>
    </GaugeFigure>
  );
}

function DiskArc({ disk }: { disk?: number }) {
  const shown = useTweened(disk);
  const sweepLength = RING_LENGTH * ARC_SWEEP;
  const filled = shown === undefined ? 0 : (shown / 100) * sweepLength;
  return (
    <GaugeFigure
      label="Disk"
      value={shown === undefined ? "..." : formatPercent(shown)}
      detail={disk === undefined ? undefined : "Root volume used"}
      colorClass="text-jade"
    >
      <svg viewBox="0 0 100 100" className="size-full rotate-135" aria-hidden>
        <circle
          cx="50"
          cy="50"
          r={RING_RADIUS}
          className="fill-none stroke-line"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={`${sweepLength} ${RING_LENGTH}`}
        />
        <circle
          cx="50"
          cy="50"
          r={RING_RADIUS}
          className="fill-none stroke-jade"
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${RING_LENGTH}`}
        />
      </svg>
    </GaugeFigure>
  );
}

const TONE_CLASSES: Record<Tone, string> = {
  calm: "text-mist border-line",
  warning: "text-ember border-ember/50",
  alarm: "text-rose border-rose/60",
};

function Chip({ label, value, tone = "calm" }: { label: string; value?: string; tone?: Tone }) {
  return (
    <div className={`flex flex-col rounded-2xl border bg-deep/70 px-3.5 py-2 ${TONE_CLASSES[tone]}`}>
      <span className="text-xs text-dim">{label}</span>
      <span key={value} className="chip-value text-lg font-normal tabular-nums">
        {value ?? "Waiting for data"}
      </span>
    </div>
  );
}

export function Readouts({ readings }: { readings: Readings }) {
  const { temperature, battery, memoryPressure, swap, diskRead, diskWrite } = readings;
  return (
    <section aria-label="Current readings" className="flex flex-col gap-8">
      <div className="grid grid-cols-3 gap-3">
        <CpuRing cpu={readings.cpu} load={readings.load} />
        <MemoryFluid used={readings.memoryUsed} total={readings.memoryTotal} />
        <DiskArc disk={readings.disk} />
      </div>
      <div className="grid grid-cols-2 gap-2.5">
        <Chip
          label="Temperature"
          value={temperature === undefined ? undefined : formatCelsius(temperature)}
          tone={temperatureTone(temperature)}
        />
        <Chip
          label="Battery"
          value={battery === undefined ? undefined : formatPercent(battery)}
          tone={batteryTone(battery)}
        />
        <Chip
          label="Memory pressure"
          value={memoryPressure === undefined ? undefined : `${memoryPressure.toFixed(1)}%`}
          tone={memoryPressureTone(memoryPressure)}
        />
        <Chip label="Swap used" value={swap === undefined ? undefined : formatBytes(swap)} />
        <Chip label="Disk read" value={diskRead === undefined ? undefined : formatBytesPerSecond(diskRead)} />
        <Chip label="Disk write" value={diskWrite === undefined ? undefined : formatBytesPerSecond(diskWrite)} />
      </div>
    </section>
  );
}
