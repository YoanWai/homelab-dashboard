import { expect, test } from "vitest";
import { alignSeries, groupRows, mergePoints, mergeSeries, newestTimestamp, type Point } from "./points";

test("merges, dedupes and trims", () => {
  const out = mergePoints([[100, 1], [200, 2]], [[200, 9], [300, 3]], 150, 300);
  expect(out).toEqual([[200, 9], [300, 3]]);
});

test("aligns series onto shared timestamps with gaps as null", () => {
  const out = alignSeries([[[1, 10], [2, 20]], [[2, 5], [3, 6]]]);
  expect(out).toEqual([[1, 2, 3], [10, 20, null], [null, 5, 6]]);
});

test("groups stream rows by series", () => {
  const out = groupRows([["a", 1, 10], ["b", 1, 5], ["a", 2, 11]]);
  expect(out).toEqual({ a: [[1, 10], [2, 11]], b: [[1, 5]] });
});

test("trims every series by the newest server timestamp, not the client clock", () => {
  const current = { a: [[100, 1], [500, 2]] as Point[], b: [[150, 7]] as Point[] };
  const out = mergeSeries(current, { a: [[1000, 3]] }, 600);
  expect(out).toEqual({ a: [[500, 2], [1000, 3]], b: [] });
});

test("finds the newest timestamp across series", () => {
  expect(newestTimestamp({ a: [[5, 1], [9, 2]], b: [[12, 3]] })).toBe(12);
  expect(newestTimestamp({})).toBe(-Infinity);
});
