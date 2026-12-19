import path from "path";
import type { NextConfig } from "next";

// Optional same-origin proxy for the single-container deployment. The
// destination is fixed to this container and cannot be supplied by a client.
const singleService = process.env.NEXT_PUBLIC_API_URL === "/api";

const nextConfig: NextConfig = {
  ...(singleService && {
    output: "standalone" as const,
    experimental: { proxyTimeout: 240_000 },
    async rewrites() {
      return [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/:path*" }];
    },
  }),
  reactStrictMode: true,
  poweredByHeader: false,
  outputFileTracingRoot: path.resolve(__dirname),
  images: {
    unoptimized: true,
  },
};

export default nextConfig;
