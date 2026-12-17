"use client";

import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import {
  Aperture,
  Box,
  Camera,
  Frame,
  Layers,
  Lightbulb,
  Palette,
  Sparkles,
} from "lucide-react";

import {
  AnimatedForm,
  BottomGradient,
  Ripple,
  TechOrbitDisplay,
} from "@/components/ui/modern-animated-sign-in";
import MetallicButton from "@/components/ui/button-metallic";

function resolvePostLoginPath(search: string): string {
  const params = new URLSearchParams(search);
  const raw = params.get("next") ?? params.get("redirect");
  if (!raw) return "/";
  const target = raw.trim();
  if (
    !target.startsWith("/") ||
    target.startsWith("//") ||
    target.startsWith("/\\") ||
    target === "/login" ||
    target.startsWith("/login?") ||
    target.startsWith("/login/")
  ) {
    return "/";
  }
  return target;
}

function GoogleMark() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12.48 10.92v3.28h7.84c-.24 1.84-.853 3.187-1.787 4.133-1.147 1.147-2.933 2.4-6.053 2.4-4.827 0-8.6-3.893-8.6-8.72s3.773-8.72 8.6-8.72c2.6 0 4.507 1.027 5.907 2.347l2.307-2.307C18.747 1.44 16.133 0 12.48 0 5.867 0 .307 5.387.307 12s5.56 12 12.173 12c3.573 0 6.267-1.173 8.373-3.36 2.16-2.16 2.84-5.213 2.84-7.667 0-.76-.053-1.467-.173-2.053H12.48z" />
    </svg>
  );
}

type OrbitIcon = {
  component: () => ReactNode;
  className: string;
  duration?: number;
  delay?: number;
  radius?: number;
  path?: boolean;
  reverse?: boolean;
};

const ORBIT_ICONS: OrbitIcon[] = [
  {
    component: () => <Box className="size-7 text-cyan-300" />,
    className: "size-[44px] border-none bg-transparent",
    duration: 20,
    delay: 20,
    radius: 100,
    path: false,
    reverse: false,
  },
  {
    component: () => <Palette className="size-7 text-fuchsia-300" />,
    className: "size-[44px] border-none bg-transparent",
    duration: 20,
    delay: 10,
    radius: 100,
    path: false,
    reverse: false,
  },
  {
    component: () => <Lightbulb className="size-8 text-amber-300" />,
    className: "size-[56px] border-none bg-transparent",
    radius: 210,
    duration: 20,
    path: false,
    reverse: false,
  },
  {
    component: () => <Layers className="size-8 text-sky-300" />,
    className: "size-[56px] border-none bg-transparent",
    radius: 210,
    duration: 20,
    delay: 20,
    path: false,
    reverse: false,
  },
  {
    component: () => <Camera className="size-7 text-emerald-300" />,
    className: "size-[44px] border-none bg-transparent",
    duration: 20,
    delay: 20,
    radius: 150,
    path: false,
    reverse: true,
  },
  {
    component: () => <Frame className="size-7 text-violet-300" />,
    className: "size-[44px] border-none bg-transparent",
    duration: 20,
    delay: 10,
    radius: 150,
    path: false,
    reverse: true,
  },
  {
    component: () => <Sparkles className="size-8 text-cyan-200" />,
    className: "size-[56px] border-none bg-transparent",
    radius: 270,
    duration: 20,
    path: false,
    reverse: true,
  },
  {
    component: () => <Aperture className="size-8 text-rose-300" />,
    className: "size-[56px] border-none bg-transparent",
    radius: 270,
    duration: 20,
    delay: 60,
    path: false,
    reverse: true,
  },
];

type Providers = { google: boolean };
type Mode = "signin" | "signup";
type LoginField = {
  label: string;
  required?: boolean;
  type: "text" | "email" | "password";
  placeholder?: string;
  onChange: (event: ChangeEvent<HTMLInputElement>) => void;
};

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [serverError, setServerError] = useState<string | undefined>(undefined);
  const [providers, setProviders] = useState<Providers | null>(null);
  const busy = useRef(false);

  const nextPath = resolvePostLoginPath(
    typeof window === "undefined" ? "" : window.location.search,
  );

  useEffect(() => {
    let cancelled = false;
    fetch("/api/auth/providers")
      .then((res) => (res.ok ? res.json() : { google: false }))
      .then((data: Partial<Providers>) => {
        if (!cancelled) {
          setProviders({ google: !!data.google });
        }
      })
      .catch(() => {
        if (!cancelled) setProviders({ google: false });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("oauth") === "done") {
      fetch("/api/auth/session-token", { credentials: "include" })
        .then((res) => {
          if (!res.ok) throw new Error("session-token failed");
          return res.json();
        })
        .then((data: { access_token: string }) => {
          localStorage.setItem("token", data.access_token);
          router.push(nextPath);
          router.refresh();
        })
        .catch(() => {
          setServerError("Sesi OAuth tidak valid. Silakan coba lagi.");
        });
    } else if (params.get("oauth") === "error") {
      setServerError(params.get("message") || "Login OAuth gagal.");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- dijalankan sekali saat mendarat dari provider
  }, []);

  const switchMode = (next: Mode) => {
    setMode(next);
    setServerError(undefined);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy.current) return;
    busy.current = true;
    setServerError(undefined);
    try {
      if (mode === "signin") {
        const formData = new FormData();
        formData.append("username", email);
        formData.append("password", password);
        const res = await fetch("/api/auth/login", { method: "POST", body: formData });
        if (!res.ok) {
          const data = await res.json().catch(() => null);
          setServerError(
            typeof data?.detail === "string"
              ? data.detail
              : "Login gagal. Periksa email dan password.",
          );
          return;
        }
        const data = await res.json();
        localStorage.setItem("token", data.access_token);
      } else {
        const res = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, email, password }),
        });
        const data = await res.json().catch(() => null);
        if (!res.ok) {
          setServerError(
            typeof data?.detail === "string" ? data.detail : "Pendaftaran gagal.",
          );
          return;
        }
        localStorage.setItem("token", data.access_token);
      }
      router.push(nextPath);
      router.refresh();
    } catch {
      setServerError("Tidak dapat menghubungi server.");
    } finally {
      busy.current = false;
    }
  };

  const startGoogle = () => {
    window.location.href = `/api/auth/google/login?next=${encodeURIComponent(nextPath)}`;
  };

  const fields: LoginField[] =
    mode === "signin"
      ? [
          {
            label: "Email",
            required: true,
            type: "email",
            placeholder: "nama@studio.com",
            onChange: (event) => setEmail(event.target.value),
          },
          {
            label: "Password",
            required: true,
            type: "password",
            placeholder: "Password Anda",
            onChange: (event) => setPassword(event.target.value),
          },
        ]
      : [
          {
            label: "Name",
            required: true,
            type: "text",
            placeholder: "Nama lengkap",
            onChange: (event) => setName(event.target.value),
          },
          {
            label: "Email",
            required: true,
            type: "email",
            placeholder: "nama@studio.com",
            onChange: (event) => setEmail(event.target.value),
          },
          {
            label: "Password",
            required: true,
            type: "password",
            placeholder: "Minimal 6 karakter",
            onChange: (event) => setPassword(event.target.value),
          },
        ];

  return (
    <section className="flex min-h-screen bg-slate-950 text-slate-100 max-lg:justify-center">
      <span className="relative flex w-1/2 flex-col justify-center overflow-hidden max-lg:hidden">
        <Ripple mainCircleSize={100} />
        <TechOrbitDisplay iconsArray={ORBIT_ICONS} text="Booth AI Studio" />
      </span>

      <span className="flex w-1/2 flex-col items-center justify-center px-6 py-10 max-lg:w-full max-lg:px-[10%]">
        <div className="w-96 max-w-full">
          <div className="mb-6 flex justify-center gap-2">
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => switchMode("signin")}
              aria-pressed={mode === "signin"}
              paused={mode !== "signin"}
              className={mode === "signin" ? undefined : "opacity-60"}
            >
              Masuk
            </MetallicButton>
            <MetallicButton
              type="button"
              size="sm"
              onClick={() => switchMode("signup")}
              aria-pressed={mode === "signup"}
              paused={mode !== "signup"}
              className={mode === "signup" ? undefined : "opacity-60"}
            >
              Daftar
            </MetallicButton>
          </div>

          <AnimatedForm
            key={mode}
            header={mode === "signin" ? "Selamat datang" : "Buat akun"}
            subHeader={
              mode === "signin"
                ? "Masuk ke Booth AI Studio"
                : "Daftar untuk mulai merancang booth"
            }
            fields={fields}
            submitButton={mode === "signin" ? "Masuk" : "Daftar"}
            errorField={serverError}
            fieldPerRow={1}
            onSubmit={handleSubmit}
          />

          {providers?.google && (
            <>
              <section className="mt-6 flex items-center gap-4">
                <hr className="flex-1 border-t border-dashed border-neutral-700" />
                <p className="text-sm text-neutral-300">atau</p>
                <hr className="flex-1 border-t border-dashed border-neutral-700" />
              </section>
              <div className="mt-4 flex flex-col gap-2">
                <button
                  className="g-button group/btn relative h-10 w-full bg-transparent font-medium outline-hidden hover:cursor-pointer"
                  type="button"
                  onClick={startGoogle}
                >
                  <span className="flex h-full w-full items-center justify-center gap-3 text-slate-200">
                    <GoogleMark />
                    {mode === "signin" ? "Masuk" : "Daftar"} dengan Google
                  </span>
                  <BottomGradient />
                </button>
              </div>
            </>
          )}
        </div>
      </span>
    </section>
  );
}
