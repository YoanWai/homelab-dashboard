import { expect, test } from "vitest";
import { alignSeries, dropReplaced, groupRows, mergePoints, mergeSeries, newestTimestamp, type Point } from "./points";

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

test("appends newer points without copying or sorting and keeps untouched series as the same array", () => {
  const untouched: Point[] = [[100, 1], [200, 2]];
  expect(mergePoints(untouched, [], 500, 300)).toBe(untouched);
  expect(mergePoints([[100, 1], [200, 2]], [[300, 3], [400, 4]], 250, 400)).toEqual([[200, 2], [300, 3], [400, 4]]);
  expect(mergePoints([[100, 1]], [], 10, 400)).toEqual([]);
});

test("falls back to a full merge when incoming points overlap or arrive out of order", () => {
  expect(mergePoints([[100, 1], [200, 2]], [[150, 9], [300, 3]], 500, 300)).toEqual([[100, 1], [150, 9], [200, 2], [300, 3]]);
  expect(mergePoints([[100, 1]], [[300, 3], [200, 2]], 500, 300)).toEqual([[100, 1], [200, 2], [300, 3]]);
});

test("trims each series by its own window", () => {
  const current = { host: [[100, 1], [900, 2]] as Point[], spark: [[100, 1], [900, 2]] as Point[] };
  const out = mergeSeries(current, { host: [[1000, 3]] }, 3600, (name) => (name === "spark" ? 300 : 3600));
  expect(out).toEqual({ host: [[100, 1], [900, 2], [1000, 3]], spark: [[900, 2]] });
});

test("averaged history replaces finer points but leaves the recent ones and other series", () => {
  const current = { a: [[100, 1], [200, 2], [300, 3], [400, 4]] as Point[], b: [[100, 7]] as Point[] };
  expect(dropReplaced(current, { a: [[200, 9]] }, 0)).toEqual({ a: [[300, 3], [400, 4]], b: [[100, 7]] });
  expect(dropReplaced(current, { a: [[400, 9]] }, 150)).toEqual({ a: [[300, 3], [400, 4]], b: [[100, 7]] });
  expect(dropReplaced(current, { a: [] }, 0)).toEqual(current);
});
