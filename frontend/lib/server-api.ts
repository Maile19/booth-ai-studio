// Fetch sisi server (React Server Component). Langsung ke FastAPI internal,
// melewati rewrite browser. Tidak dipakai di client.
const SERVER_API = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8001";

export async function serverGet<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(`${SERVER_API}/api${path}`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}
