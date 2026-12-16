export type Viewer = { name: string; method: "access" | "password" | "guest" };

export type Session = { host: string | null; viewer: Viewer | null; password_login: boolean; login_required: boolean };

const LOGIN_HEADERS = ["cookie", "cf-access-jwt-assertion"];
// Python never treats a request with one of these as a guest. Keep in step with PROXY_HEADERS in server/dashboard/auth.py.
const PROXY_HEADERS = ["cf-ray", "cf-connecting-ip", "cdn-loop", "forwarded", "via", "x-real-ip"];

export function forwardedHeaders(incoming: Headers): Record<string, string> {
  const forwarded: Record<string, string> = { "x-forwarded-host": incoming.get("host") ?? "" };
  for (const name of [...LOGIN_HEADERS, ...PROXY_HEADERS]) {
    const value = incoming.get(name);
    if (value !== null) forwarded[name] = value;
  }
  return forwarded;
}

export function isSignedOut(response: Pick<Response, "status" | "type">): boolean {
  return response.status === 401 || response.type === "opaqueredirect";
}

/** Reloads the page when the login ended, so the server can show the sign-in page. */
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(path, { cache: "no-store", redirect: "manual", ...init });
  if (isSignedOut(response)) window.location.reload();
  return response;
}

export function loginError(status: number, retryAfter: string | null): string {
  if (status === 401) return "That password is wrong. Try again.";
  if (status === 429) return `Too many wrong passwords. Wait ${retryAfter ?? "60"} seconds, then try again.`;
  return "The dashboard could not check your password. Try again.";
}
