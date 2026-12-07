
"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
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

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const router = useRouter();

  const handleLogin = async () => {
    const formData = new FormData();
    formData.append("username", email);
    formData.append("password", password);
    const res = await fetch("/api/auth/login", { method: "POST", body: formData });
    if (res.ok) {
        const data = await res.json();
        localStorage.setItem("token", data.access_token);
        router.push(resolvePostLoginPath(window.location.search));
        router.refresh();
    } else {
        alert("Login failed");
    }
  };

  return (
    <div className="p-8">
      <input type="text" placeholder="Email" onChange={(e) => setEmail(e.target.value)} className="border p-2" />
      <input type="password" placeholder="Password" onChange={(e) => setPassword(e.target.value)} className="border p-2" />
      <MetallicButton onClick={handleLogin}>Login</MetallicButton>
    </div>
  );
}
