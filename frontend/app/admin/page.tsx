"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { apiGet, apiPostJson } from "@/lib/api";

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
    <div className="p-8">
      <h1 className="text-2xl font-bold mb-4">Admin Dashboard</h1>
      <div className="flex border-b mb-4">
        {["references", "lora-trainer", "rab", "system-monitor"].map((tab) => (
          <button
            key={tab}
            className={`px-4 py-2 capitalize ${activeTab === tab ? "border-b-2 border-blue-500" : ""}`}
            onClick={() => setActiveTab(tab)}
          >
            {tab.replace("-", " ")}
          </button>
        ))}
      </div>
      <div>
        {activeTab === "references" && <ReferencesTab />}
        {activeTab === "lora-trainer" && <LorasTab />}
        {activeTab === "rab" && <RabTab />}
        {activeTab === "system-monitor" && <MetricsTab />}
      </div>

    </div>
  );
}

function ReferencesTab() {
  const [refs, setRefs] = useState<ReferenceItem[]>([]);
  useEffect(() => {
    apiGet<ReferenceItem[]>("/admin/references").then((data) => setRefs(data));
  }, []);
  return (
    <div>
      <h2 className="font-bold">References</h2>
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
  useEffect(() => {
    apiGet<Record<string, unknown>>("/admin/rab-config").then(setRab);
  }, []);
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

