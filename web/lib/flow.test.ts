import { expect, test } from "vitest";
import { particlesPerSecond, travelSeconds } from "./flow";

test("no traffic means no particles", () => {
  expect(particlesPerSecond(0)).toBe(0);
  expect(particlesPerSecond(undefined)).toBe(0);
});

test("particle density grows with traffic and is capped", () => {
  expect(particlesPerSecond(50)).toBe(1);
  expect(particlesPerSecond(1024 ** 2)).toBeGreaterThan(particlesPerSecond(1024));
  expect(particlesPerSecond(1e12)).toBe(48);
});

test("busier links move faster, within bounds", () => {
  expect(travelSeconds(0)).toBeCloseTo(3.2);
  expect(travelSeconds(1e6)).toBeLessThan(travelSeconds(1e3));
  expect(travelSeconds(1e15)).toBe(0.9);
});
