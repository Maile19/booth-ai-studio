"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { apiGet } from "@/lib/api";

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

type LoraItem = {
  id: string;
  name: string;
  training_status: string;
};

type RabConfig = Record<string, unknown>;
type SystemMetrics = Record<string, unknown>;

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
        {["references", "loras", "rab", "metrics"].map((tab) => (
          <button
            key={tab}
            className={`px-4 py-2 capitalize ${activeTab === tab ? "border-b-2 border-blue-500" : ""}`}
            onClick={() => setActiveTab(tab)}
          >
            {tab}
          </button>
        ))}
      </div>
      <div>
        {activeTab === "references" && <ReferencesTab />}
        {activeTab === "loras" && <LorasTab />}
        {activeTab === "rab" && <RabTab />}
        {activeTab === "metrics" && <MetricsTab />}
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

function LorasTab() {
  const [loras, setLoras] = useState<LoraItem[]>([]);
  useEffect(() => {
    apiGet<LoraItem[]>("/admin/loras").then((data) => setLoras(data));
  }, []);
  return (
    <div>
      <h2 className="font-bold">LoRA Models</h2>
      {loras.map((l) => (
        <div key={l.id} className="p-2 border-b">
          {l.name} - {l.training_status}
        </div>
      ))}
    </div>
  );
}

function RabTab() {
  const [rab, setRab] = useState<RabConfig | null>(null);
  useEffect(() => {
    apiGet<RabConfig>("/admin/rab-config").then(setRab);
  }, []);
  return (
    <div>
      <h2 className="font-bold">RAB Config</h2>
      <pre>{JSON.stringify(rab, null, 2)}</pre>
    </div>
  );
}

function MetricsTab() {
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  useEffect(() => {
    apiGet<SystemMetrics>("/admin/metrics").then(setMetrics);
  }, []);
  return (
    <div>
      <h2 className="font-bold">System Metrics</h2>
      <pre>{JSON.stringify(metrics, null, 2)}</pre>
    </div>
  );
}
