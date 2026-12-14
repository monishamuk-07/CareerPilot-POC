import type { NextConfig } from "next";

/**
 * FastAPI base URL, read on the server only (never exposed to the browser).
 * The browser calls /api/v1/* on the frontend origin and Next.js forwards the
 * request, so the HttpOnly auth cookies stay first-party in dev and production.
 */
const backendUrl = (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/+$/, "");

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendUrl}/api/v1/:path*`,
      },
    ];
  },
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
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
