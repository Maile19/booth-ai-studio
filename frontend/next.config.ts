import type { NextConfig } from "next";

// Backend FastAPI internal. Frontend (5050) mem-proxy /api/* ke sini.
const API_INTERNAL_URL = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  // cacheComponents sengaja tidak diaktifkan: aplikasi ini selalu menampilkan data
  // live dari FastAPI (project/aset berubah tiap upload), dan flag tersebut
  // melarang `export const dynamic = "force-dynamic"` di route segment.
  // Dev diakses lewat 127.0.0.1:5050 — tanpa ini Next memblokir resource /_next/hmr
  // dan React tidak pernah hydrate (halaman stuck di state loading).
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  turbopack: {
    root: __dirname,
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API_INTERNAL_URL}/api/:path*`,
      },
      // Media lokal (STORAGE_BACKEND=local) dilayani FastAPI di /media.
      // Di produksi URL aset berupa absolut ke R2/S3, jadi rewrite ini tidak terpakai.
      {
        source: "/media/:path*",
        destination: `${API_INTERNAL_URL}/media/:path*`,
      },
    ];
  },
};

export default nextConfig;
