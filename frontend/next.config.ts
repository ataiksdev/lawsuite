import type { NextConfig } from "next";
import path from "node:path";
import vercelConfig from "./vercel.json";

// Same-origin API proxy: the browser calls /api/*, and the Next server
// forwards it to the backend, so the httpOnly refresh-token cookie is
// first-party. On Vercel, vercel.json does the same for production; this
// covers `next start` hosts such as the Render staging service. Set
// API_PROXY_TARGET at build time (e.g. https://lawmate-staging-api.onrender.com).
const apiProxyTarget = process.env.API_PROXY_TARGET?.replace(/\/$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  typescript: {
    ignoreBuildErrors: false,
  },
  reactStrictMode: true,
  // Keep trailing slashes on proxied API paths: FastAPI routes like /matters/
  // would otherwise redirect to the backend's own origin, which the CSP blocks.
  skipTrailingSlashRedirect: true,
  allowedDevOrigins: ['192.168.18.5', 'https://sphinxian-shu-untraveled.ngrok-free.dev'],
  // Without this, Next.js infers the workspace root by walking up for the
  // nearest lockfile — an unrelated package-lock.json in the user's home
  // directory gets picked up, which makes `output: "standalone"` nest
  // server.js many directories deep instead of at .next/standalone/server.js.
  // Pinning it here keeps the build deterministic regardless of what else
  // happens to sit above this repo on disk.
  turbopack: {
    root: path.join(__dirname),
  },
  // Vercel applies vercel.json's security headers (CSP included) itself;
  // elsewhere apply the same ones here so staging tests what production serves.
  async headers() {
    return process.env.VERCEL ? [] : vercelConfig.headers;
  },
  async rewrites() {
    return apiProxyTarget
      ? [
          { source: "/api/:path*/", destination: `${apiProxyTarget}/:path*/` },
          { source: "/api/:path*", destination: `${apiProxyTarget}/:path*` },
        ]
      : [];
  },
};

export default nextConfig;
