declare namespace Cloudflare {
  interface GlobalProps {
    mainModule: typeof import("./index");
  }
  interface Env {
    WATCH: DurableObjectNamespace<import("./index").Watch>;
    WATCH_TOKEN: string;
    NTFY_TOPIC: string;
    NTFY_URL?: string;
    GRACE_SECONDS?: string;
    WATCH_NAME?: string;
  }
}

interface SubtleCrypto {
  timingSafeEqual(a: ArrayBuffer, b: ArrayBuffer): boolean;
}
