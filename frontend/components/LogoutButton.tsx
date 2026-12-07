"use client";

import { useState } from "react";

import { logout } from "@/lib/api";
import MetallicButton from "@/components/ui/button-metallic";

export function LogoutButton() {
  const [busy, setBusy] = useState(false);

  return (
    <MetallicButton
      type="button"
      disabled={busy}
      onClick={() => {
        setBusy(true);
        void logout();
      }}
    >
      {busy ? "Keluar…" : "Keluar"}
    </MetallicButton>
  );
}
