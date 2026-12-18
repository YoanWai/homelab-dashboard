"use client";

import { useEffect, useMemo, useRef, type ReactNode } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { formatTimeTick } from "@/lib/format";
import { easeOutCubic, usePrefersReducedMotion } from "@/lib/motion";
import { PALETTE, withAlpha } from "@/lib/palette";
import { alignSeries } from "@/lib/points";
import type { SeriesData } from "@/lib/series";

export type StripLine = { name: string; color: string };

const CHART_HEIGHT = 116;
const SCROLL_MILLISECONDS = 800;
const CLIPPED_LABEL_SHARE = 0.05;

function timeLabels(chart: uPlot, ticks: number[]): string[] {
  const { min, max } = chart.scales.x;
  const span = max! - min!;
  return ticks.map((tick) => ((tick - min!) / span < CLIPPED_LABEL_SHARE ? "" : formatTimeTick(tick, span)));
}

function makeDot(color: string) {
  const dot = document.createElement("span");
  dot.className = "strip-dot";
  dot.style.setProperty("--dot-color", color);
  const ring = document.createElement("span");
  dot.append(ring);
  return { dot, ring };
}

export function StripChart({
  title,
  summary,
  lines,
  data,
  windowSeconds,
  formatValue,
  yMax,
  height = CHART_HEIGHT,
}: {
  title: string;
  summary: ReactNode;
  lines: StripLine[];
  data: SeriesData;
  windowSeconds: number;
  formatValue: (value: number) => string;
  yMax?: number;
  height?: number;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const plotRef = useRef<uPlot | null>(null);
  const dotsRef = useRef<ReturnType<typeof makeDot>[]>([]);
  const yMaxRef = useRef(yMax);
  const reducedMotion = usePrefersReducedMotion();
  const aligned = useMemo(() => alignSeries(lines.map((line) => data[line.name] ?? [])), [lines, data]);
  const newest = aligned[0].at(-1);

  useEffect(() => {
    yMaxRef.current = yMax;
  }, [yMax]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const font = `500 11px ${getComputedStyle(container).fontFamily}`;
    const axis = {
      stroke: PALETTE.dim,
      font,
      grid: { stroke: withAlpha(PALETTE.line, 0.8), width: 1 },
      ticks: { show: false },
    };
    const plot = new uPlot(
      {
        width: container.clientWidth,
        height,
        padding: [10, 4, 0, 4],
        legend: { show: false },
        cursor: { show: false },
        scales: {
          x: { time: true },
          y: {
            range: (_plot, _min, max) => [0, yMaxRef.current ?? (max > 0 ? max * 1.2 : 1)],
          },
        },
        axes: [
          { ...axis, size: 26, space: 80, values: timeLabels },
          {
            ...axis,
            side: 1,
            size: 64,
            space: 36,
            values: (_plot, ticks) => ticks.map(formatValue),
            splits: yMaxRef.current === undefined ? undefined : (chart: uPlot) => [0, chart.scales.y.max! / 2, chart.scales.y.max!],
          },
        ],
        series: [
          {},
          ...lines.map((line) => ({
            stroke: line.color,
            width: 2,
            spanGaps: true,
            points: { show: false },
            fill: (chart: uPlot) => {
              const gradient = chart.ctx.createLinearGradient(0, chart.bbox.top, 0, chart.bbox.top + chart.bbox.height);
              gradient.addColorStop(0, withAlpha(line.color, 0.32));
              gradient.addColorStop(1, withAlpha(line.color, 0));
              return gradient;
            },
          })),
        ],
        hooks: {
          draw: [
            (chart) => {
              dotsRef.current.forEach(({ dot }, index) => {
                const values = chart.data[index + 1];
                const lastIndex = chart.data[0].length - 1;
                const value = values?.[lastIndex];
                const visible = lastIndex >= 0 && value !== null && value !== undefined;
                dot.style.opacity = visible ? "1" : "0";
                if (!visible) return;
                const left = chart.valToPos(chart.data[0][lastIndex], "x");
                const top = chart.valToPos(value, "y");
                dot.style.transform = `translate(${left}px, ${top}px)`;
              });
            },
          ],
        },
      },
      alignSeries(lines.map(() => [])),
      container,
    );
    dotsRef.current = lines.map((line) => makeDot(line.color));
    plot.over.append(...dotsRef.current.map(({ dot }) => dot));
    plotRef.current = plot;
    const observer = new ResizeObserver(() => plot.setSize({ width: container.clientWidth, height }));
    observer.observe(container);
    return () => {
      observer.disconnect();
      plot.destroy();
      plotRef.current = null;
    };
  }, [height, lines, formatValue]);

  useEffect(() => {
    const plot = plotRef.current;
    if (!plot || newest === undefined) return;
    plot.setData(aligned, false);
    const target = { min: newest - windowSeconds, max: newest };
    const fromMin = plot.scales.x.min;
    const fromMax = plot.scales.x.max;
    if (reducedMotion || fromMin === undefined || fromMax === undefined || fromMax <= fromMin) {
      plot.setScale("x", target);
      return;
    }
    for (const { ring } of dotsRef.current) {
      ring.animate(
        [
          { transform: "scale(1)", opacity: 0.9 },
          { transform: "scale(4)", opacity: 0 },
        ],
        { duration: 1400, easing: "ease-out" },
      );
    }
    const startedAt = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const progress = easeOutCubic(Math.min(1, (now - startedAt) / SCROLL_MILLISECONDS));
      plot.setScale("x", {
        min: fromMin + (target.min - fromMin) * progress,
        max: fromMax + (target.max - fromMax) * progress,
      });
      if (progress < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [aligned, newest, windowSeconds, reducedMotion]);

  return (
    <div className="grid gap-x-6 gap-y-2 border-t border-line py-5 md:grid-cols-[13rem_1fr] md:items-center">
      <div className="flex items-baseline justify-between gap-4 md:flex-col md:items-start md:gap-1">
        <h3 className="text-sm font-medium text-dim">{title}</h3>
        {summary}
      </div>
      <div className="relative min-w-0">
        <div ref={containerRef} className="strip-plot" />
        {newest === undefined && (
          <p className="absolute inset-0 grid place-items-center text-sm text-dim">Waiting for data</p>
        )}
      </div>
    </div>
  );
}
