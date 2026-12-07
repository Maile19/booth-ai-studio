"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiGet, apiPostJson } from "@/lib/api";
import { ReferenceHarvesterPanel } from "@/components/admin/ReferenceHarvesterPanel";
import { LogoutButton } from "@/components/LogoutButton";

const ADMIN_TABS = [
  { id: "references", label: "Referensi" },
  { id: "reference-console", label: "Galeri Referensi & Harvester" },
  { id: "lora-trainer", label: "LoRA Trainer" },
  { id: "rab", label: "RAB Config" },
  { id: "system-monitor", label: "System Monitor" },
] as const;

// ... inside AdminPage:
type User = {
  id: string;
  email: string;
  role: "admin" | "user";
};

type ReferenceItem = {
  id: string;
  category_slug: string;
  status: string;
};

// Remove unused types: LoraItem, RabConfig, SystemMetrics


export default function AdminPage() {
  const [activeTab, setActiveTab] = useState("references");
  const [user, setUser] = useState<User | null>(null);
  const router = useRouter();

  useEffect(() => {
    apiGet<User>("/auth/me")
      .then((u) => {
        if (u.role !== "admin") {
          alert("Access Denied: Admin only");
          router.push("/");
        } else {
          setUser(u);
        }
      })
      .catch(() => router.push("/login"));
  }, [router]);

  if (!user) return <div>Loading...</div>;

  return (
    <div className="p-4 sm:p-8">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold sm:text-2xl">Admin Dashboard</h1>
        <Link
          href="/"
          className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900/70 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:border-cyan-400/50 hover:text-white"
        >
          ← Halaman Utama
        </Link>
        <LogoutButton />
      </div>
      <div className="flex flex-wrap gap-1 border-b border-white/10 pb-px">
        {ADMIN_TABS.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              aria-current={active ? "page" : undefined}
              className={`-mb-px border-b-2 px-3 py-2 text-[11px] font-semibold transition-all duration-300 sm:px-4 sm:text-xs ${
                active
                  ? "border-cyan-300 bg-gradient-to-b from-cyan-400/10 to-transparent text-white shadow-[0_0_24px_rgba(0,240,255,0.10)]"
                  : "border-transparent text-slate-400 hover:border-white/20 hover:text-slate-200"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      <div className="pt-4">
        {activeTab === "references" && <ReferencesTab />}
        {activeTab === "reference-console" && <ReferenceHarvesterPanel />}
        {activeTab === "lora-trainer" && <LorasTab />}
        {activeTab === "rab" && <RabTab />}
        {activeTab === "system-monitor" && <MetricsTab />}
      </div>

    </div>
  );
}

type RefsPage = {
  items?: ReferenceItem[];
  total?: number;
  page?: number;
  page_size?: number;
  total_pages?: number;
};

const TAB_PAGE_SIZE = 24;

function ReferencesTab() {
  const [refs, setRefs] = useState<ReferenceItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [paging, setPaging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setPaging(true);
    apiGet<ReferenceItem[] | RefsPage>(`/admin/references?page=1&limit=${TAB_PAGE_SIZE}`)
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data) ? data : (data?.items ?? []);
        setRefs(items);
        setTotal(Array.isArray(data) ? items.length : (data?.total ?? items.length));
        setTotalPages(
          Array.isArray(data) ? 1 : (data?.total_pages ?? 1),
        );
        setPage(1);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Gagal memuat referensi");
      })
      .finally(() => {
        if (!cancelled) setPaging(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function gotoPage(target: number) {
    if (paging || target < 1 || target > totalPages) return;
    setPaging(true);
    apiGet<ReferenceItem[] | RefsPage>(`/admin/references?page=${target}&limit=${TAB_PAGE_SIZE}`)
      .then((data) => {
        const items = Array.isArray(data) ? data : (data?.items ?? []);
        // Ganti halaman (bukan akumulasi).
        setRefs(items);
        setTotal(Array.isArray(data) ? items.length : (data?.total ?? items.length));
        setPage(target);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Gagal memuat referensi");
      })
      .finally(() => {
        setPaging(false);
      });
  }

  const rangeStart = total === 0 ? 0 : (page - 1) * TAB_PAGE_SIZE + 1;
  const rangeEnd = Math.min(page * TAB_PAGE_SIZE, total);
  return (
    <div>
      <h2 className="font-bold">References</h2>
      {error && (
        <div className="mt-2 rounded border border-red-800 bg-red-950/40 p-2 text-sm text-red-200">
          Gagal memuat referensi: {error}
        </div>
      )}
      {!error && refs.length === 0 && (
        <div className="p-2 text-sm text-slate-400">Belum ada referensi.</div>
      )}
      {refs.map((r) => (
        <div key={r.id} className="p-2 border-b">
          {r.category_slug} - {r.status}
        </div>
      ))}
      <p className="mt-2 font-mono text-[11px] text-slate-500">
        Menampilkan {rangeStart}–{rangeEnd} dari {total} referensi
      </p>
      {totalPages > 1 && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={paging || page <= 1}
            onClick={() => gotoPage(page - 1)}
            className="rounded-full border border-slate-700 px-4 py-1.5 text-xs text-slate-200 hover:border-cyan-400/50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            « Prev
          </button>
          <span className="font-mono text-[11px] text-slate-400">
            Hal {page} / {totalPages}
          </span>
          <button
            type="button"
            disabled={paging || page >= totalPages}
            onClick={() => void gotoPage(page + 1)}
            className="rounded-full border border-slate-700 px-4 py-1.5 text-xs text-slate-200 hover:border-cyan-400/50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next »
          </button>
        </div>
      )}
    </div>
  );
}

type LoraJob = {
  id: string;
  name: string;
  status: string;
  /** Kolom opsional: respons lama/parsial menurunkannya, jangan melempar render. */
  trigger_word?: string;
  artifact_url?: string;
  created_at?: string | null;
};

const LORA_STATUS_STYLES: Record<string, { badge: string; dot: string }> = {
  queued: { badge: "border-amber-300/30 bg-amber-400/10 text-amber-100", dot: "bg-amber-300" },
  running: { badge: "border-cyan-300/40 bg-cyan-400/15 text-cyan-100", dot: "bg-cyan-300" },
  completed: { badge: "border-emerald-300/30 bg-emerald-400/10 text-emerald-100", dot: "bg-emerald-300" },
  succeeded: { badge: "border-emerald-300/30 bg-emerald-400/10 text-emerald-100", dot: "bg-emerald-300" },
  failed: { badge: "border-rose-300/30 bg-rose-400/10 text-rose-100", dot: "bg-rose-300" },
};

function formatLoraDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// ... inside AdminPage:

function LorasTab() {
  const [jobs, setJobs] = useState<LoraJob[]>([]);
  const [name, setName] = useState("");
  const [trigger, setTrigger] = useState("");

  const loadJobs = () => apiGet<LoraJob[]>("/admin/lora-jobs").then(setJobs);
  
  useEffect(() => {
    loadJobs();
  }, []);

  const handleTrain = async () => {
    await apiPostJson("/admin/lora-jobs", { name, trigger_word: trigger });
    loadJobs();
  };

  const activateJob = async (id: string) => {
    await apiPostJson(`/admin/lora-jobs/${id}/activate`, {});
    loadJobs();
  };

  return (
    <div className="w-full min-w-0 max-w-full space-y-4 overflow-x-clip">
      <section className="overflow-hidden rounded-3xl border border-white/10 bg-[#070912]/85 shadow-[0_24px_80px_rgba(0,0,0,0.35)] backdrop-blur-xl">
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-white/10 bg-gradient-to-r from-white/[0.045] via-transparent to-cyan-400/[0.05] px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="font-mono text-[10px] font-bold tracking-[0.2em] text-cyan-300/80">02</span>
              <h2 className="text-sm font-bold text-[#F8FAFC] sm:text-base">Buat Job Training LoRA</h2>
            </div>
            <p className="mt-1 max-w-3xl text-[11px] leading-relaxed text-slate-400">
              Mulai training LoRA dengan nama dan trigger word. Job muncul di bawah dengan status real-time.
            </p>
          </div>
          <span
            className="notranslate rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-slate-400"
            translate="no"
          >
            <span>{jobs.length}</span>
            <span> job</span>
          </span>
        </header>
        <div className="p-4 sm:p-5">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
            <label className="flex min-w-0 flex-col gap-1">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Name</span>
              <input
                placeholder="booth minimalist modern"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full min-w-0 rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-cyan-300/60"
              />
            </label>
            <label className="flex min-w-0 flex-col gap-1">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Trigger Word</span>
              <input
                placeholder="booth minimalist"
                value={trigger}
                onChange={(e) => setTrigger(e.target.value)}
                className="w-full min-w-0 rounded-xl border border-white/10 bg-[#0B0E18] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 outline-none transition focus:border-fuchsia-300/60"
              />
            </label>
            <button
              type="button"
              onClick={handleTrain}
              className="inline-flex w-full items-center justify-center rounded-xl bg-gradient-to-r from-cyan-400/20 via-sky-500/20 to-fuchsia-400/20 px-4 py-2 text-[12px] font-bold text-white ring-1 ring-inset ring-cyan-300/40 transition hover:shadow-[0_0_30px_rgba(0,240,255,0.22)] active:scale-[0.99] md:w-auto"
            >
              <span>Start Training</span>
            </button>
          </div>
        </div>
      </section>

      {jobs.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-3xl border border-dashed border-white/10 px-6 py-10 text-center">
          <div className="text-2xl text-slate-600">◇</div>
          <p className="text-xs font-semibold text-slate-300">Belum ada job training LoRA.</p>
          <p className="max-w-sm text-[11px] leading-relaxed text-slate-500">
            Buat job pertama dari form di atas.
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {jobs.map((job) => {
            const style = LORA_STATUS_STYLES[job.status] ?? {
              badge: "border-slate-300/20 bg-slate-400/10 text-slate-200",
              dot: "bg-slate-400",
            };
            const trigger = (job.trigger_word ?? "").trim();
            return (
              <article
                key={job.id}
                className="notranslate rounded-2xl border border-white/10 bg-white/[0.025] p-3 transition-colors hover:border-white/20"
                translate="no"
              >
                <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <p className="min-w-0 break-words text-[12px] font-bold text-[#F8FAFC]">
                        <span>{job.name}</span>
                      </p>
                      {trigger && (
                        <span
                          className="inline-flex shrink-0 items-center rounded-full border border-fuchsia-300/25 bg-fuchsia-400/10 px-2 py-0.5 font-mono text-[9px] text-fuchsia-100"
                          title="Trigger word"
                        >
                          <span>{trigger}</span>
                        </span>
                      )}
                      <span
                        className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[9px] font-bold ${style.badge}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
                        <span>{job.status}</span>
                      </span>
                    </div>
                    <p className="mt-1 font-mono text-[9px] text-slate-500">
                      <span>{formatLoraDate(job.created_at)}</span>
                    </p>
                  </div>
                  {job.status === "succeeded" && (
                    <button
                      type="button"
                      onClick={() => activateJob(job.id)}
                      className="shrink-0 rounded-xl border border-emerald-300/30 bg-emerald-400/10 px-3 py-1.5 text-[10px] font-bold text-emerald-100 transition hover:bg-emerald-400/20"
                    >
                      <span>Activate</span>
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

function RabTab() {
  const [rab, setRab] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    apiGet<Record<string, unknown>>("/admin/rab-config")
      .then((data) => {
        setRab(data);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Gagal memuat RAB config");
      });
  }, []);
  if (error) {
    return (
      <div className="rounded border border-red-800 bg-red-950/40 p-3 text-sm text-red-200">
        Gagal memuat RAB config: {error}
      </div>
    );
  }
  if (!rab) return <div>Loading...</div>;
  return (
    <div>
      <h2 className="font-bold">RAB Config</h2>
      <pre>{JSON.stringify(rab, null, 2)}</pre>
    </div>
  );
}

type SystemMetricsData = {
  system: {
    cpu_load_1min: number;
    mem_percent: number;
    disk_percent: number;
    uptime_seconds: number;
  };
  database: Record<string, number>;
  integrations: Record<string, string>;
};

function MetricsTab() {
  const [metrics, setMetrics] = useState<SystemMetricsData | null>(null);
  useEffect(() => {
    apiGet<SystemMetricsData>("/admin/system-monitor").then(setMetrics);
  }, []);
  if (!metrics) return <div>Loading...</div>;
  return (
    <div className="space-y-4">
      <h2 className="font-bold">System Metrics</h2>
      <div className="grid grid-cols-2 gap-4">
        <div className="border p-2">CPU Load: {metrics.system.cpu_load_1min}</div>
        <div className="border p-2">Memory: {metrics.system.mem_percent}%</div>
        <div className="border p-2">Disk: {metrics.system.disk_percent}%</div>
        <div className="border p-2">Uptime: {Math.floor(metrics.system.uptime_seconds/3600)}h</div>
      </div>
      <h3 className="font-bold">Database Counts</h3>
      <pre>{JSON.stringify(metrics.database, null, 2)}</pre>
      <h3 className="font-bold">Integrations</h3>
      <pre>{JSON.stringify(metrics.integrations, null, 2)}</pre>
    </div>
  );
}

