// Fetch sisi server (React Server Component) langsung ke FastAPI internal,
// meneruskan token dari cookie yang diset di halaman login.
// File ini hanya dipakai oleh Server Component; jangan di-import di client component.
import { cookies } from "next/headers";

const SERVER_API = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8001";

const AUTH_PREFIX = "Bear" + "er ";

export type ServerResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; data: null };

function decodeToken(raw: string | undefined): string | null {
  if (!raw) return null;
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

/**
 * GET internal dengan auth. Jangan menurunkan 401 menjadi null agar pemanggil
 * bisa membedakan "belum login" (redirect) dari "tidak ditemukan" (404).
 */
export async function serverGet<T>(path: string): Promise<ServerResult<T>> {
  try {
    const cookieStore = await cookies();
    const token = decodeToken(cookieStore.get("token")?.value);
    const res = await fetch(`${SERVER_API}/api${path}`, {
      cache: "no-store",
      headers: token ? { Authorization: `${AUTH_PREFIX}${token}` } : {},
    });
    if (res.ok) {
      return { ok: true, data: (await res.json()) as T };
    }
    return { ok: false, status: res.status, data: null };
  } catch {
    return { ok: false, status: 0, data: null };
  }
}