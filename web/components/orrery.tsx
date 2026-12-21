"use client";

import { useEffect, useRef, type CSSProperties } from "react";
import { satelliteGlow, satelliteRadius } from "@/lib/containers";
import { diskDashSpeed, particlesPerSecond, travelSeconds } from "@/lib/flow";
import { formatBytes, formatBytesPerSecond, formatCelsius, formatCpuShare, formatLoad, formatPercent } from "@/lib/format";
import { easeOutCubic, usePrefersReducedMotion } from "@/lib/motion";
import { PALETTE, withAlpha } from "@/lib/palette";
import { batteryTone, temperatureTone, type Tone } from "@/lib/tones";

export type MachineState = {
  cpu?: number;
  load?: number;
  memoryUsed?: number;
  memoryTotal?: number;
  disk?: number;
  diskRead?: number;
  diskWrite?: number;
  receive?: number;
  transmit?: number;
  temperature?: number;
  battery?: number;
};

export type Satellite = { name: string; color: string; memory?: number; cpu?: number };

type Vector = { x: number; y: number };
type Particle = { progress: number; duration: number; wobble: number };
type Lane = { particles: Particle[]; spawnDebt: number };

type Scene = {
  width: number;
  height: number;
  shown: { cpu: number; memory: number; disk: number; temperature: number; battery: number };
  breathPhase: number;
  wavePhase: number;
  orbitAngle: number;
  satelliteAngle: number;
  dashOffset: number;
  inbound: Lane;
  outbound: Lane;
  ripples: number[];
};

const INTRO_SECONDS = 1.6;
const MAX_PARTICLES_PER_LANE = 220;
const MAX_RIPPLES = 3;
const TONE_COLORS: Record<Tone, string> = {
  calm: PALETTE.mist,
  warning: PALETTE.ember,
  alarm: PALETTE.rose,
};

function geometry(width: number, height: number) {
  const unit = Math.min(width, height);
  const core = { x: width * 0.5, y: height * 0.55 };
  const coreRadius = unit * (width < 520 ? 0.17 : 0.15);
  return {
    scale: Math.min(1.25, Math.max(0.9, unit / 480)),
    core,
    coreRadius,
    internet: { x: width * 0.17, y: height * 0.17 },
    internetRadius: coreRadius * 0.36,
    disk: { x: width * 0.83, y: height * 0.86 },
    diskRadius: coreRadius * 0.5,
    memory: { x: width * 0.17, y: height * 0.86 },
    memoryRadius: coreRadius * 0.5,
    orbitRadius: coreRadius * 1.9,
    satelliteOrbitRadius: coreRadius * 2.25,
  };
}

type Geometry = ReturnType<typeof geometry>;

function laneControl(from: Vector, to: Vector, bend: number): Vector {
  const midX = (from.x + to.x) / 2;
  const midY = (from.y + to.y) / 2;
  const length = Math.hypot(to.x - from.x, to.y - from.y);
  return {
    x: midX + ((to.y - from.y) / length) * bend,
    y: midY - ((to.x - from.x) / length) * bend,
  };
}

function bezier(from: Vector, control: Vector, to: Vector, progress: number): Vector {
  const rest = 1 - progress;
  return {
    x: rest * rest * from.x + 2 * rest * progress * control.x + progress * progress * to.x,
    y: rest * rest * from.y + 2 * rest * progress * control.y + progress * progress * to.y,
  };
}

function lanePath(layout: Geometry, bend: number) {
  const { internet, internetRadius, core } = layout;
  const distance = Math.hypot(core.x - internet.x, core.y - internet.y);
  const from = {
    x: internet.x + ((core.x - internet.x) / distance) * internetRadius,
    y: internet.y + ((core.y - internet.y) / distance) * internetRadius,
  };
  return { from, control: laneControl(from, core, bend), to: core };
}

function chipColor(value: number | undefined, tone: Tone): string {
  return value === undefined ? PALETTE.dim : TONE_COLORS[tone];
}

function stepLane(lane: Lane, rate: number | undefined, deltaSeconds: number) {
  lane.spawnDebt += particlesPerSecond(rate) * deltaSeconds;
  while (lane.spawnDebt >= 1) {
    lane.spawnDebt -= 1;
    if (lane.particles.length < MAX_PARTICLES_PER_LANE) {
      lane.particles.push({
        progress: 0,
        duration: travelSeconds(rate) * (0.85 + Math.random() * 0.3),
        wobble: Math.random() * 2 - 1,
      });
    }
  }
  for (const particle of lane.particles) particle.progress += deltaSeconds / particle.duration;
  lane.particles = lane.particles.filter((particle) => particle.progress < 1);
}

function drawLane(
  ctx: CanvasRenderingContext2D,
  lane: Lane,
  path: ReturnType<typeof lanePath>,
  color: string,
  reverse: boolean,
  layout: Geometry,
) {
  const wobbleSpan = layout.coreRadius * 0.12;
  const pointAt = (progress: number, wobble: number) => {
    const along = reverse ? 1 - progress : progress;
    const point = bezier(path.from, path.control, path.to, along);
    const sway = Math.sin(progress * Math.PI) * wobble * wobbleSpan;
    return { x: point.x + sway * 0.7, y: point.y + sway * 0.7 };
  };
  ctx.globalCompositeOperation = "lighter";
  for (const particle of lane.particles) {
    const head = pointAt(particle.progress, particle.wobble);
    const tail = pointAt(Math.max(0, particle.progress - 0.06), particle.wobble);
    const fade = Math.sin(particle.progress * Math.PI);
    ctx.strokeStyle = withAlpha(color, 0.5 * fade);
    ctx.lineWidth = 1.6 * layout.scale;
    ctx.beginPath();
    ctx.moveTo(tail.x, tail.y);
    ctx.lineTo(head.x, head.y);
    ctx.stroke();
    ctx.fillStyle = withAlpha(color, 0.18 * fade);
    ctx.beginPath();
    ctx.arc(head.x, head.y, 5 * layout.scale, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = withAlpha(color, fade);
    ctx.beginPath();
    ctx.arc(head.x, head.y, 1.8 * layout.scale, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalCompositeOperation = "source-over";
}

function drawText(
  ctx: CanvasRenderingContext2D,
  text: string,
  position: Vector,
  size: number,
  weight: number,
  color: string,
  fontFamily: string,
) {
  ctx.font = `${weight} ${size}px ${fontFamily}`;
  ctx.fillStyle = color;
  ctx.fillText(text, position.x, position.y);
}

function drawSatellites(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  satellites: Satellite[],
  highlighted: string | null,
  layout: Geometry,
  alpha: number,
): Vector[] {
  const { core, satelliteOrbitRadius, scale } = layout;
  const largestMemory = Math.max(0, ...satellites.map((satellite) => satellite.memory ?? 0));
  ctx.globalCompositeOperation = "lighter";
  const positions = satellites.map((satellite, index) => {
    const angle = scene.satelliteAngle + (index / satellites.length) * Math.PI * 2;
    const center = {
      x: core.x + Math.cos(angle) * satelliteOrbitRadius,
      y: core.y + Math.sin(angle) * satelliteOrbitRadius,
    };
    const radius = satelliteRadius(satellite.memory, largestMemory) * scale * alpha;
    const glow = satelliteGlow(satellite.cpu);
    const isHighlighted = satellite.name === highlighted;
    if (isHighlighted) {
      ctx.strokeStyle = withAlpha(satellite.color, 0.35);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(core.x, core.y);
      ctx.lineTo(center.x, center.y);
      ctx.stroke();
    }
    const haloRadius = radius * (2.2 + 2.8 * glow) + (isHighlighted ? 6 * scale : 0);
    const halo = ctx.createRadialGradient(center.x, center.y, radius * 0.5, center.x, center.y, haloRadius);
    halo.addColorStop(0, withAlpha(satellite.color, 0.55 * glow * alpha));
    halo.addColorStop(1, withAlpha(satellite.color, 0));
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(center.x, center.y, haloRadius, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = withAlpha(satellite.color, (0.35 + 0.65 * glow) * alpha);
    ctx.beginPath();
    ctx.arc(center.x, center.y, radius, 0, Math.PI * 2);
    ctx.fill();
    return center;
  });
  ctx.globalCompositeOperation = "source-over";
  return positions;
}

function drawScene(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  machine: MachineState,
  satellites: Satellite[],
  highlighted: string | null,
  intro: number,
  fontFamily: string,
): Vector[] {
  const layout = geometry(scene.width, scene.height);
  const { core, coreRadius, scale } = layout;
  const appear = (start: number) => easeOutCubic(Math.min(1, Math.max(0, (intro - start) / 0.5)));
  ctx.clearRect(0, 0, scene.width, scene.height);
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  const roomToEdge = Math.min(core.x, core.y, scene.height - core.y, scene.width - core.x);
  const ringSpacing = coreRadius * 0.75;
  ctx.lineWidth = 1;
  for (let ring = 1; ring * ringSpacing < roomToEdge; ring += 1) {
    ctx.strokeStyle = withAlpha(PALETTE.line, 1 - (ring * ringSpacing) / roomToEdge);
    ctx.beginPath();
    ctx.arc(core.x, core.y, ringSpacing * ring, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * appear(ring * 0.05));
    ctx.stroke();
  }

  const inboundPath = lanePath(layout, coreRadius * 0.55);
  const outboundPath = lanePath(layout, -coreRadius * 0.55);
  const lanesAlpha = appear(0.3);
  for (const [path, color] of [[inboundPath, PALETTE.signal], [outboundPath, PALETTE.signalSoft]] as const) {
    ctx.strokeStyle = withAlpha(color, 0.14 * lanesAlpha);
    ctx.lineWidth = 1.2 * scale;
    ctx.beginPath();
    ctx.moveTo(path.from.x, path.from.y);
    ctx.quadraticCurveTo(path.control.x, path.control.y, path.to.x, path.to.y);
    ctx.stroke();
  }
  drawLane(ctx, scene.inbound, inboundPath, PALETTE.signal, false, layout);
  drawLane(ctx, scene.outbound, outboundPath, PALETTE.signalSoft, true, layout);

  ctx.setLineDash([3 * scale, 7 * scale]);
  ctx.lineDashOffset = scene.dashOffset;
  ctx.lineWidth = 1.4 * scale;
  for (const [target, color] of [[layout.disk, PALETTE.jade], [layout.memory, PALETTE.ember]] as const) {
    ctx.strokeStyle = withAlpha(color, 0.45 * appear(0.45));
    ctx.beginPath();
    ctx.moveTo(core.x, core.y);
    ctx.lineTo(target.x, target.y);
    ctx.stroke();
  }
  ctx.setLineDash([4 * scale, 6 * scale]);
  ctx.lineDashOffset = 0;
  ctx.strokeStyle = withAlpha(PALETTE.line, appear(0.2));
  ctx.beginPath();
  ctx.arc(core.x, core.y, layout.orbitRadius, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);

  const cpuFraction = scene.shown.cpu / 100;
  const breath = (Math.sin(scene.breathPhase) + 1) / 2;
  const coreAlpha = appear(0);
  const glowRadius = coreRadius * (1.3 + 0.18 * breath + 0.5 * cpuFraction);
  const glow = ctx.createRadialGradient(core.x, core.y, coreRadius * 0.6, core.x, core.y, glowRadius);
  glow.addColorStop(0, withAlpha(PALETTE.aurora, (0.22 + 0.4 * cpuFraction) * coreAlpha));
  glow.addColorStop(1, withAlpha(PALETTE.aurora, 0));
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(core.x, core.y, glowRadius, 0, Math.PI * 2);
  ctx.fill();

  for (const age of scene.ripples) {
    ctx.strokeStyle = withAlpha(PALETTE.signal, 0.5 * (1 - age));
    ctx.lineWidth = 1.5 * scale;
    ctx.beginPath();
    ctx.arc(core.x, core.y, coreRadius * (1.05 + age * 1.2), 0, Math.PI * 2);
    ctx.stroke();
  }

  const bodyRadius = coreRadius * coreAlpha;
  ctx.fillStyle = PALETTE.deep;
  ctx.beginPath();
  ctx.arc(core.x, core.y, bodyRadius, 0, Math.PI * 2);
  ctx.fill();

  ctx.lineCap = "round";
  ctx.lineWidth = 3 * scale;
  ctx.strokeStyle = withAlpha(PALETTE.line, coreAlpha);
  ctx.beginPath();
  ctx.arc(core.x, core.y, bodyRadius, 0, Math.PI * 2);
  ctx.stroke();
  if (machine.cpu !== undefined) {
    ctx.strokeStyle = PALETTE.aurora;
    ctx.beginPath();
    ctx.arc(core.x, core.y, bodyRadius, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * cpuFraction * coreAlpha);
    ctx.stroke();
  }
  ctx.lineCap = "butt";

  drawText(ctx, machine.cpu === undefined ? "..." : formatPercent(scene.shown.cpu), { x: core.x, y: core.y - coreRadius * 0.12 }, 34 * scale, 300, withAlpha(PALETTE.mist, coreAlpha), fontFamily);
  drawText(ctx, "CPU", { x: core.x, y: core.y + coreRadius * 0.25 }, 12 * scale, 500, withAlpha(PALETTE.aurora, coreAlpha), fontFamily);
  if (machine.load !== undefined) {
    drawText(ctx, `Load ${formatLoad(machine.load)}`, { x: core.x, y: core.y + coreRadius + 22 * scale }, 12 * scale, 500, withAlpha(PALETTE.dim, coreAlpha), fontFamily);
  }

  const internetAlpha = appear(0.25);
  const { internet, internetRadius } = layout;
  ctx.fillStyle = withAlpha(PALETTE.deep, internetAlpha);
  ctx.strokeStyle = withAlpha(PALETTE.signal, 0.8 * internetAlpha);
  ctx.lineWidth = 1.5 * scale;
  ctx.beginPath();
  ctx.arc(internet.x, internet.y, internetRadius * internetAlpha, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.beginPath();
  ctx.ellipse(internet.x, internet.y, internetRadius * 0.45 * internetAlpha, internetRadius * internetAlpha, 0, 0, Math.PI * 2);
  ctx.moveTo(internet.x - internetRadius * internetAlpha, internet.y);
  ctx.lineTo(internet.x + internetRadius * internetAlpha, internet.y);
  ctx.stroke();
  ctx.textAlign = "left";
  const internetTextX = internet.x + internetRadius + 12 * scale;
  drawText(ctx, "Internet", { x: internetTextX, y: internet.y - 30 * scale }, 13 * scale, 600, withAlpha(PALETTE.mist, internetAlpha), fontFamily);
  drawText(ctx, machine.receive === undefined ? "In: waiting for data" : `In ${formatBytesPerSecond(machine.receive)}`, { x: internetTextX, y: internet.y - 12 * scale }, 12 * scale, 500, withAlpha(PALETTE.signal, internetAlpha), fontFamily);
  drawText(ctx, machine.transmit === undefined ? "Out: waiting for data" : `Out ${formatBytesPerSecond(machine.transmit)}`, { x: internetTextX, y: internet.y + 4 * scale }, 12 * scale, 500, withAlpha(PALETTE.signalSoft, internetAlpha), fontFamily);
  ctx.textAlign = "center";

  const diskAlpha = appear(0.4);
  const { disk, diskRadius } = layout;
  ctx.fillStyle = withAlpha(PALETTE.deep, diskAlpha);
  ctx.beginPath();
  ctx.arc(disk.x, disk.y, diskRadius * diskAlpha, 0, Math.PI * 2);
  ctx.fill();
  ctx.lineWidth = 4 * scale;
  ctx.strokeStyle = withAlpha(PALETTE.line, diskAlpha);
  ctx.stroke();
  if (machine.disk !== undefined) {
    ctx.strokeStyle = withAlpha(PALETTE.jade, diskAlpha);
    ctx.beginPath();
    ctx.arc(disk.x, disk.y, diskRadius * diskAlpha, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * scene.shown.disk) / 100);
    ctx.stroke();
  }
  drawText(ctx, machine.disk === undefined ? "..." : formatPercent(scene.shown.disk), disk, 15 * scale, 400, withAlpha(PALETTE.mist, diskAlpha), fontFamily);
  drawText(ctx, "Disk", { x: disk.x, y: disk.y - diskRadius - 14 * scale }, 12 * scale, 600, withAlpha(PALETTE.jade, diskAlpha), fontFamily);
  if (machine.diskRead !== undefined && machine.diskWrite !== undefined) {
    ctx.textAlign = "right";
    const diskTextX = disk.x - diskRadius - 12 * scale;
    drawText(ctx, `Read ${formatBytesPerSecond(machine.diskRead)}`, { x: diskTextX, y: disk.y - 8 * scale }, 11 * scale, 500, withAlpha(PALETTE.jade, diskAlpha), fontFamily);
    drawText(ctx, `Write ${formatBytesPerSecond(machine.diskWrite)}`, { x: diskTextX, y: disk.y + 8 * scale }, 11 * scale, 500, withAlpha(PALETTE.jadeSoft, diskAlpha), fontFamily);
    ctx.textAlign = "center";
  }

  const memoryAlpha = appear(0.4);
  const { memory, memoryRadius } = layout;
  const memoryRadiusNow = memoryRadius * memoryAlpha;
  ctx.fillStyle = withAlpha(PALETTE.deep, memoryAlpha);
  ctx.beginPath();
  ctx.arc(memory.x, memory.y, memoryRadiusNow, 0, Math.PI * 2);
  ctx.fill();
  if (hasMemoryData(machine) && memoryRadiusNow > 0) {
    const liquidRadius = memoryRadiusNow * 0.9;
    const level = memory.y + liquidRadius - 2 * liquidRadius * scene.shown.memory;
    ctx.save();
    ctx.beginPath();
    ctx.arc(memory.x, memory.y, liquidRadius, 0, Math.PI * 2);
    ctx.clip();
    const amplitude = memoryRadius * 0.07;
    const wave = () => {
      ctx.beginPath();
      for (let x = -liquidRadius; x <= liquidRadius; x += 3) {
        ctx.lineTo(memory.x + x, level + Math.sin(x * 0.08 + scene.wavePhase) * amplitude);
      }
    };
    wave();
    ctx.lineTo(memory.x + liquidRadius, memory.y + liquidRadius);
    ctx.lineTo(memory.x - liquidRadius, memory.y + liquidRadius);
    ctx.closePath();
    const liquid = ctx.createLinearGradient(0, level, 0, memory.y + liquidRadius);
    liquid.addColorStop(0, withAlpha(PALETTE.ember, 0.38));
    liquid.addColorStop(1, withAlpha(PALETTE.ember, 0.04));
    ctx.fillStyle = liquid;
    ctx.fill();
    wave();
    ctx.strokeStyle = withAlpha(PALETTE.ember, 0.9 * memoryAlpha);
    ctx.lineWidth = 1.5 * scale;
    ctx.stroke();
    ctx.restore();
  }
  ctx.lineWidth = 3 * scale;
  ctx.strokeStyle = withAlpha(PALETTE.line, memoryAlpha);
  ctx.beginPath();
  ctx.arc(memory.x, memory.y, memoryRadiusNow, 0, Math.PI * 2);
  ctx.stroke();
  const hasMemory = hasMemoryData(machine);
  drawText(ctx, hasMemory ? formatPercent(scene.shown.memory * 100) : "...", memory, 15 * scale, 400, withAlpha(PALETTE.mist, memoryAlpha), fontFamily);
  drawText(ctx, "Memory", { x: memory.x, y: memory.y - memoryRadius - 14 * scale }, 12 * scale, 600, withAlpha(PALETTE.ember, memoryAlpha), fontFamily);
  if (hasMemory) {
    drawText(ctx, `${formatBytes(machine.memoryUsed ?? 0)} of ${formatBytes(machine.memoryTotal ?? 0)}`, { x: memory.x, y: memory.y + memoryRadius + 16 * scale }, 11 * scale, 500, withAlpha(PALETTE.ember, memoryAlpha), fontFamily);
  }

  const satellitePositions = drawSatellites(ctx, scene, satellites, highlighted, layout, appear(0.6));

  const chipsAlpha = appear(0.55);
  const chips = [
    {
      label: "Temperature",
      value: machine.temperature === undefined ? "Waiting" : formatCelsius(scene.shown.temperature),
      color: chipColor(machine.temperature, temperatureTone(machine.temperature)),
      angle: scene.orbitAngle,
    },
    {
      label: "Battery",
      value: machine.battery === undefined ? "Waiting" : formatPercent(scene.shown.battery),
      color: chipColor(machine.battery, batteryTone(machine.battery)),
      angle: scene.orbitAngle + Math.PI,
    },
  ];
  const chipWidth = 96 * scale;
  const chipHeight = 42 * scale;
  for (const chip of chips) {
    const center = {
      x: core.x + Math.cos(chip.angle) * layout.orbitRadius,
      y: core.y + Math.sin(chip.angle) * layout.orbitRadius,
    };
    ctx.fillStyle = withAlpha(PALETTE.deep, 0.92 * chipsAlpha);
    ctx.strokeStyle = withAlpha(chip.color, 0.7 * chipsAlpha);
    ctx.lineWidth = 1.2 * scale;
    ctx.beginPath();
    ctx.roundRect(center.x - chipWidth / 2, center.y - chipHeight / 2, chipWidth, chipHeight, chipHeight / 2);
    ctx.fill();
    ctx.stroke();
    drawText(ctx, chip.value, { x: center.x, y: center.y - 6 * scale }, 15 * scale, 500, withAlpha(chip.color, chipsAlpha), fontFamily);
    drawText(ctx, chip.label, { x: center.x, y: center.y + 11 * scale }, 10 * scale, 500, withAlpha(PALETTE.dim, chipsAlpha), fontFamily);
  }
  return satellitePositions;
}

function hasMemoryData(machine: MachineState): boolean {
  return machine.memoryUsed !== undefined && Boolean(machine.memoryTotal);
}

function targets(machine: MachineState) {
  return {
    cpu: machine.cpu ?? 0,
    memory: machine.memoryUsed !== undefined && machine.memoryTotal ? machine.memoryUsed / machine.memoryTotal : 0,
    disk: machine.disk ?? 0,
    temperature: machine.temperature ?? 0,
    battery: machine.battery ?? 0,
  };
}

function describe(machine: MachineState): string {
  const parts = [
    machine.cpu !== undefined && `CPU ${formatPercent(machine.cpu)}`,
    machine.load !== undefined && `load ${formatLoad(machine.load)}`,
    machine.memoryUsed !== undefined && machine.memoryTotal && `memory ${formatBytes(machine.memoryUsed)} of ${formatBytes(machine.memoryTotal)}`,
    machine.disk !== undefined && `disk ${formatPercent(machine.disk)} used`,
    machine.receive !== undefined && `receiving ${formatBytesPerSecond(machine.receive)}`,
    machine.transmit !== undefined && `sending ${formatBytesPerSecond(machine.transmit)}`,
    machine.diskRead !== undefined && `disk reading ${formatBytesPerSecond(machine.diskRead)}`,
    machine.diskWrite !== undefined && `disk writing ${formatBytesPerSecond(machine.diskWrite)}`,
    machine.temperature !== undefined && `temperature ${formatCelsius(machine.temperature)}`,
    machine.battery !== undefined && `battery ${formatPercent(machine.battery)}`,
  ].filter(Boolean);
  return parts.length ? `Server diagram: ${parts.join(", ")}` : "Server diagram: waiting for data";
}

function satelliteDetail(satellite: Satellite): string {
  const cpu = satellite.cpu === undefined ? "CPU waiting" : `CPU ${formatCpuShare(satellite.cpu)}`;
  return satellite.memory === undefined ? cpu : `${cpu}, ${formatBytes(satellite.memory)}`;
}

export function Orrery({
  machine,
  satellites,
  pulseKey,
  onSelectSatellite,
}: {
  machine: MachineState;
  satellites: Satellite[];
  pulseKey: number | null;
  onSelectSatellite: (name: string) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const machineRef = useRef(machine);
  const satellitesRef = useRef(satellites);
  const highlightedRef = useRef<string | null>(null);
  const buttonsRef = useRef(new Map<string, HTMLButtonElement>());
  const sceneRef = useRef<Scene | null>(null);
  const redrawRef = useRef<() => void>(() => {});
  const reducedMotion = usePrefersReducedMotion();

  useEffect(() => {
    machineRef.current = machine;
    satellitesRef.current = satellites;
    if (!satellites.some((satellite) => satellite.name === highlightedRef.current)) highlightedRef.current = null;
    if (reducedMotion) redrawRef.current();
  }, [machine, satellites, reducedMotion]);

  useEffect(() => {
    const scene = sceneRef.current;
    if (pulseKey === null || reducedMotion || !scene || document.visibilityState === "hidden") return;
    scene.ripples = [...scene.ripples, 0].slice(-MAX_RIPPLES);
  }, [pulseKey, reducedMotion]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const fontFamily = getComputedStyle(canvas).fontFamily;
    const scene: Scene = {
      width: 0,
      height: 0,
      shown: reducedMotion ? targets(machineRef.current) : targets({}),
      breathPhase: 0,
      wavePhase: 0,
      orbitAngle: -Math.PI / 5,
      satelliteAngle: -Math.PI / 2,
      dashOffset: 0,
      inbound: { particles: [], spawnDebt: 0 },
      outbound: { particles: [], spawnDebt: 0 },
      ripples: [],
    };
    sceneRef.current = scene;

    const resize = () => {
      const pixelRatio = window.devicePixelRatio || 1;
      scene.width = canvas.clientWidth;
      scene.height = canvas.clientHeight;
      canvas.width = Math.round(scene.width * pixelRatio);
      canvas.height = Math.round(scene.height * pixelRatio);
      ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    };

    const draw = (intro: number) => {
      const positions = drawScene(ctx, scene, machineRef.current, satellitesRef.current, highlightedRef.current, intro, fontFamily);
      satellitesRef.current.forEach((satellite, index) => {
        const button = buttonsRef.current.get(satellite.name);
        if (button) button.style.transform = `translate(${positions[index].x}px, ${positions[index].y}px)`;
      });
    };

    const drawStatic = () => {
      scene.shown = targets(machineRef.current);
      draw(1);
    };

    let frame = 0;
    let lastTime = 0;
    let introElapsed = 0;
    const tick = (now: number) => {
      const deltaSeconds = lastTime ? Math.min(0.1, (now - lastTime) / 1000) : 0;
      lastTime = now;
      introElapsed += deltaSeconds;
      const machineNow = machineRef.current;
      const goal = targets(machineNow);
      const blend = 1 - Math.exp(-deltaSeconds * 3);
      for (const key of Object.keys(goal) as (keyof typeof goal)[]) {
        scene.shown[key] += (goal[key] - scene.shown[key]) * blend;
      }
      const diskTraffic = machineNow.diskRead === undefined ? undefined : machineNow.diskRead + (machineNow.diskWrite ?? 0);
      scene.breathPhase += deltaSeconds * Math.PI * 2 * (0.25 + (scene.shown.cpu / 100) * 1.4);
      scene.wavePhase += deltaSeconds * 2.2;
      scene.orbitAngle += deltaSeconds * 0.12;
      if (highlightedRef.current === null) scene.satelliteAngle -= deltaSeconds * 0.05;
      scene.dashOffset -= deltaSeconds * diskDashSpeed(diskTraffic);
      scene.ripples = scene.ripples.map((age) => age + deltaSeconds / 1.4).filter((age) => age < 1);
      if (introElapsed > INTRO_SECONDS * 0.5) {
        stepLane(scene.inbound, machineNow.receive, deltaSeconds);
        stepLane(scene.outbound, machineNow.transmit, deltaSeconds);
      }
      draw(introElapsed / INTRO_SECONDS);
      frame = requestAnimationFrame(tick);
    };

    const start = () => {
      cancelAnimationFrame(frame);
      lastTime = 0;
      frame = requestAnimationFrame(tick);
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") cancelAnimationFrame(frame);
      else start();
    };

    const observer = new ResizeObserver(() => {
      resize();
      if (reducedMotion) drawStatic();
    });
    observer.observe(canvas);
    resize();
    if (reducedMotion) {
      redrawRef.current = drawStatic;
      drawStatic();
    } else {
      document.addEventListener("visibilitychange", onVisibilityChange);
      if (document.visibilityState === "visible") start();
    }
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      redrawRef.current = () => {};
    };
  }, [reducedMotion]);

  const highlight = (name: string | null) => {
    highlightedRef.current = name;
    redrawRef.current();
  };

  return (
    <>
      <canvas ref={canvasRef} role="img" aria-label={describe(machine)} className="block h-full w-full" />
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        {satellites.map((satellite) => {
          const detail = satelliteDetail(satellite);
          return (
            <button
              key={satellite.name}
              ref={(node) => {
                if (!node) return;
                buttonsRef.current.set(satellite.name, node);
                return () => {
                  buttonsRef.current.delete(satellite.name);
                };
              }}
              type="button"
              className="satellite"
              style={{ "--satellite-color": satellite.color } as CSSProperties}
              aria-label={`Container ${satellite.name}, ${detail}. Show details`}
              onClick={() => onSelectSatellite(satellite.name)}
              onFocus={() => highlight(satellite.name)}
              onBlur={() => highlight(null)}
              onPointerEnter={() => highlight(satellite.name)}
              onPointerLeave={() => highlight(null)}
            >
              <span className="satellite-label" aria-hidden>
                <span className="font-medium text-mist">{satellite.name}</span>
                <span className="text-dim tabular-nums">{detail}</span>
              </span>
            </button>
          );
        })}
      </div>
    </>
  );
}
