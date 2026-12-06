"use client";

import { useEffect } from "react";
import Link from "next/link";

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Terjadi gangguan pada tampilan halaman:", error);
  }, [error]);

  return (
    <main className="flex min-h-full flex-1 items-center justify-center p-4 sm:p-8">
      <div
        translate="no"
        className="notranslate w-full max-w-md rounded-3xl border border-white/10 bg-[#070912]/85 px-5 py-8 text-center shadow-[0_24px_80px_rgba(0,0,0,0.35)] backdrop-blur-xl"
      >
        <div className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-full border border-rose-300/25 bg-rose-400/10 text-rose-200">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="h-5 w-5"
            aria-hidden="true"
          >
            <path d="M12 3 2.8 20h18.4L12 3Z" />
            <path d="M12 10v4.5" />
            <path d="M12 17.2v.2" />
          </svg>
        </div>
        <h1 className="text-base font-bold text-[#F8FAFC] sm:text-lg">
          <span>Terjadi gangguan pada tampilan halaman</span>
        </h1>
        <p className="mx-auto mt-2 max-w-sm text-[12px] leading-relaxed text-slate-400">
          <span>Data Anda tetap aman. Silakan coba lagi atau kembali ke beranda.</span>
        </p>
        {error.digest && (
          <p className="mt-2 font-mono text-[10px] text-slate-600">
            <span>Ref: </span>
            <span>{error.digest}</span>
          </p>
        )}
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            onClick={() => reset()}
            className="inline-flex items-center gap-2 rounded-full bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 px-4 py-2 text-[12px] font-bold text-white ring-1 ring-inset ring-cyan-300/40 transition hover:shadow-[0_0_30px_rgba(0,240,255,0.22)] active:scale-[0.99]"
          >
            <span>Coba Lagi</span>
          </button>
          <Link
            href="/"
            className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-4 py-2 text-[12px] font-semibold text-slate-300 transition hover:border-white/25 hover:text-white"
          >
            <span>Kembali ke Beranda</span>
          </Link>
        </div>
      </div>
    </main>
  );
}
