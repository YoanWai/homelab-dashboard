import { expect, test } from "vitest";
import { forwardedHeaders, isSignedOut, loginError } from "./session";

test("the server render forwards the login and the real host only", () => {
  const incoming = new Headers({
    host: "dash.example.com",
    "x-forwarded-host": "127.0.0.1:7110",
    cookie: "a=1",
    "cf-access-jwt-assertion": "jwt",
    "x-other": "no",
  });
  expect(forwardedHeaders(incoming)).toEqual({
    "x-forwarded-host": "dash.example.com",
    cookie: "a=1",
    "cf-access-jwt-assertion": "jwt",
  });
  expect(forwardedHeaders(new Headers({ host: "h" }))).toEqual({ "x-forwarded-host": "h" });
});

test("a refused request or a redirect to a login page means signed out", () => {
  expect(isSignedOut({ status: 401, type: "basic" })).toBe(true);
  expect(isSignedOut({ status: 0, type: "opaqueredirect" })).toBe(true);
  expect(isSignedOut({ status: 403, type: "basic" })).toBe(false);
  expect(isSignedOut({ status: 200, type: "basic" })).toBe(false);
});

test("login errors say what to do", () => {
  expect(loginError(401, null)).toContain("wrong");
  expect(loginError(429, "8")).toContain("Wait 8 seconds");
  expect(loginError(502, null)).toContain("could not check");
});

test("the server render forwards proxy markers, so a proxied page request is never a guest", () => {
  const incoming = new Headers({ host: "127.0.0.1:7110", "cf-ray": "1", "x-real-ip": "2" });
  expect(forwardedHeaders(incoming)).toEqual({ "x-forwarded-host": "127.0.0.1:7110", "cf-ray": "1", "x-real-ip": "2" });
});
