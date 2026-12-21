"use client";

import { formatBytes, formatBytesPerSecond, formatCelsius, formatPercent } from "@/lib/format";
import { batteryTone, memoryPressureTone, temperatureTone, type Tone } from "@/lib/tones";

export type Readings = {
  cpu?: number;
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
    <section aria-label="Current readings">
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
