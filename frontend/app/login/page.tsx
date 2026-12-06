
"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";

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
        document.cookie = `token=${encodeURIComponent(data.access_token)}; path=/; SameSite=Lax${window.location.protocol === "https:" ? "; Secure" : ""}`;
        router.push("/admin");
    } else {
        alert("Login failed");
    }
  };

  return (
    <div className="p-8">
      <input type="text" placeholder="Email" onChange={(e) => setEmail(e.target.value)} className="border p-2" />
      <input type="password" placeholder="Password" onChange={(e) => setPassword(e.target.value)} className="border p-2" />
      <button onClick={handleLogin} className="bg-blue-500 text-white p-2">Login</button>
    </div>
  );
}
