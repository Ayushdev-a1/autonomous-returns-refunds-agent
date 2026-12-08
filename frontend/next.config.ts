import type { NextConfig } from "next";

const backend = new URL(process.env.ARR_API_ORIGIN ?? "http://127.0.0.1:8000");
if (!["http:", "https:"].includes(backend.protocol) || backend.href !== backend.origin + "/") {
  throw new Error("ARR_API_ORIGIN must be an HTTP or HTTPS origin");
}

const config: NextConfig = {
  poweredByHeader: false,
  turbopack: { root: __dirname },
  async headers() {
    return [{ source: "/api/:path*", headers: [{ key: "Cache-Control", value: "no-store" }] }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend.origin}/:path*` }];
  },
};

export default config;
