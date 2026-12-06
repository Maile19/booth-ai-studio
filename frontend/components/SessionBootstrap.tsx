"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { bootstrapSession } from "@/lib/api";

export function SessionBootstrap() {
  const router = useRouter();

  useEffect(() => {
    let active = true;
    void bootstrapSession().then((restored) => {
      if (active && restored) router.refresh();
    });
    return () => {
      active = false;
    };
  }, [router]);

  return null;
}
