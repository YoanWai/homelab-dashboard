"use client";

import { useState, type FormEvent } from "react";
import { loginError } from "@/lib/session";

export function SignIn({ passwordLogin }: { passwordLogin: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const password = new FormData(event.currentTarget).get("password");
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (response.ok) {
        window.location.reload();
        return;
      }
      setError(loginError(response.status, response.headers.get("retry-after")));
    } catch (failure) {
      console.error("sign in failed", failure);
      setError(loginError(0, null));
    }
    setBusy(false);
  };

  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <section className="intro-rise w-full max-w-sm rounded-3xl border border-line bg-deep/80 p-8">
        <span className="live-dot mb-6 text-signal" aria-hidden>
          <span />
        </span>
        <h1 className="text-2xl font-semibold text-mist">Sign in</h1>
        {passwordLogin ? (
          <form onSubmit={submit} className="mt-6 flex flex-col gap-4">
            <input type="text" name="username" autoComplete="username" value="owner" readOnly hidden />
            <label className="flex flex-col gap-2 text-sm text-dim">
              Password
              <input
                type="password"
                name="password"
                autoComplete="current-password"
                required
                autoFocus
                aria-describedby={error ? "sign-in-error" : undefined}
                className="rounded-xl border border-line bg-night px-4 py-3 text-base text-mist"
              />
            </label>
            {error && (
              <p id="sign-in-error" role="alert" className="text-sm text-ember">
                {error}
              </p>
            )}
            <button
              type="submit"
              disabled={busy}
              className="rounded-full border border-signal/40 bg-signal/10 px-5 py-2.5 text-sm font-medium text-signal-soft transition-colors hover:bg-signal/20 disabled:opacity-60"
            >
              {busy ? "Signing in" : "Sign in"}
            </button>
          </form>
        ) : (
          <p className="mt-3 text-sm text-dim">Open this dashboard through its Cloudflare Access address to sign in.</p>
        )}
      </section>
    </main>
  );
}

export function SignOut() {
  const signOut = async () => {
    await fetch("/api/logout", { method: "POST" });
    window.location.reload();
  };
  return (
    <button type="button" onClick={signOut} className="text-sm text-dim underline-offset-4 hover:text-mist hover:underline">
      Sign out
    </button>
  );
}
