const PYTHON_URL = process.env.PYTHON_URL ?? "http://127.0.0.1:8001";

// A rewrite would print the whole URL, with the secret token, whenever Python is down.
async function ping(_request: Request, { params }: RouteContext<"/ping/[token]">) {
  const { token } = await params;
  try {
    const response = await fetch(`${PYTHON_URL}/ping/${encodeURIComponent(token)}`, { method: "POST", cache: "no-store" });
    return new Response(await response.text(), { status: response.status });
  } catch {
    console.error("a heartbeat ping was lost, the API is not answering");
    return new Response("unavailable", { status: 503 });
  }
}

export { ping as GET, ping as HEAD, ping as POST };
