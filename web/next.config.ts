import type { NextConfig } from "next";

const pythonUrl = process.env.PYTHON_URL ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  output: "standalone",
  compress: false,
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${pythonUrl}/api/:path*` },
      { source: "/ping/:path*", destination: `${pythonUrl}/ping/:path*` },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
