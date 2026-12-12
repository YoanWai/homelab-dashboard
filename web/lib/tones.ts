export type Tone = "calm" | "warning" | "alarm";

export function temperatureTone(celsius: number | undefined): Tone {
  if (celsius === undefined) return "calm";
  if (celsius >= 80) return "alarm";
  return celsius >= 70 ? "warning" : "calm";
}

export function batteryTone(percent: number | undefined): Tone {
  return percent !== undefined && percent <= 20 ? "alarm" : "calm";
}

export function memoryPressureTone(percent: number | undefined): Tone {
  return percent !== undefined && percent >= 10 ? "warning" : "calm";
}
