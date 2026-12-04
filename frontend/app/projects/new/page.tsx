import Link from "next/link";

import BoothSetupForm from "@/components/BoothSetupForm";

export default function NewProjectPage() {
  return (
    <main className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto flex max-w-4xl flex-col gap-8 px-6 py-14">
        <header className="flex flex-col gap-2">
          <Link href="/" className="text-xs uppercase tracking-widest text-slate-500 hover:text-slate-300">
            ← Kembali
          </Link>
          <h1 className="text-3xl font-semibold tracking-tight">Setup Dimensi Booth</h1>
          <p className="max-w-2xl text-sm leading-relaxed text-slate-400">
            Tentukan ukuran nyata booth (cm) dan tipe bukaan. Dimensi ini menjadi skala acuan
            kanvas — 1 cm di dunia nyata dipetakan konsisten ke piksel di tahap editor.
          </p>
        </header>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/30 p-6">
          <BoothSetupForm />
        </section>
      </div>
    </main>
  );
}
