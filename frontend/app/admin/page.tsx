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

function ReferencesTab() {
  const [refs, setRefs] = useState<ReferenceItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    apiGet<ReferenceItem[]>("/admin/references")
      .then((data) => {
        setRefs(data);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Gagal memuat referensi");
      });
  }, []);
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
    </div>
  );
}

type LoraJob = {
  id: string;
  name: string;
  status: string;
  trigger_word: string;
  artifact_url?: string;
};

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
    <div className="space-y-4">
      <h2 className="font-bold">LoRA Training Jobs</h2>
      <div className="flex gap-2">
        <input placeholder="Name" value={name} onChange={e => setName(e.target.value)} className="border p-1" />
        <input placeholder="Trigger Word" value={trigger} onChange={e => setTrigger(e.target.value)} className="border p-1" />
        <button onClick={handleTrain} className="bg-blue-500 text-white px-2 py-1">Start Training</button>
      </div>
      {jobs.length === 0 && (
        <div className="p-2 text-sm text-slate-400">Belum ada job training LoRA.</div>
      )}
      {jobs.map((j) => (
        <div key={j.id} className="p-2 border-b flex justify-between">
          <div>{j.name} ({j.trigger_word}) - {j.status}</div>
          {j.status === 'succeeded' && <button onClick={() => activateJob(j.id)} className="bg-green-500 text-white px-2 py-1">Activate</button>}
        </div>
      ))}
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

