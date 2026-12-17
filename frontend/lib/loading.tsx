"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { FluxLoadingDock } from "@/components/ui/flux-loading-dock";

/** Grace period before background fetch activity reveals the dock. */
const AUTO_SHOW_DELAY_MS = 350;

type Entry = { id: number; label: string | null };

interface LoadingContextValue {
  /** Show the global loader; returns a handle for `hide`. */
  show: (label?: string | null) => number;
  /** Hide one entry previously shown. Unknown ids are ignored. */
  hide: (id: number) => void;
}

const LoadingContext = createContext<LoadingContextValue>({
  show: () => 0,
  hide: () => {},
});

export function useLoading(): LoadingContextValue {
  return useContext(LoadingContext);
}

/**
 * Show the global floating loader while `active` is true. One-line wiring for
 * long operations that `fetch` tracking cannot see (local ML, canvas export,
 * XHR uploads) or that outlive a single request (render polling).
 */
export function useLoadingWhile(active: boolean, label?: string | null) {
  const { show, hide } = useLoading();
  useEffect(() => {
    if (!active) return;
    const id = show(label ?? null);
    return () => hide(id);
  }, [active, label, show, hide]);
}

/**
 * Global loading state. Every `window.fetch` call is tracked automatically —
 * page data, applies, deletes, saves — and the dock appears once activity
 * lasts past a short grace period, so fast polls never flicker it. Use
 * `show`/`hide` (or `useLoadingWhile`) for the long operations listed above.
 */
export function LoadingProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [autoActive, setAutoActive] = useState(false);
  const idRef = useRef(0);
  const inFlight = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = useCallback((label?: string | null) => {
    const id = ++idRef.current;
    setEntries((prev) => [...prev, { id, label: label ?? null }]);
    return id;
  }, []);

  const hide = useCallback((id: number) => {
    setEntries((prev) => prev.filter((entry) => entry.id !== id));
  }, []);

  useEffect(() => {
    const original = window.fetch;
    const begin = () => {
      inFlight.current += 1;
      if (inFlight.current === 1 && timer.current === null) {
        timer.current = setTimeout(() => {
          timer.current = null;
          if (inFlight.current > 0) setAutoActive(true);
        }, AUTO_SHOW_DELAY_MS);
      }
    };
    const end = () => {
      inFlight.current = Math.max(0, inFlight.current - 1);
      if (inFlight.current === 0) {
        if (timer.current !== null) {
          clearTimeout(timer.current);
          timer.current = null;
        }
        setAutoActive(false);
      }
    };
    const patched: typeof fetch = (...args) => {
      begin();
      return original(...args).finally(end);
    };
    window.fetch = patched;
    return () => {
      window.fetch = original;
      if (timer.current !== null) {
        clearTimeout(timer.current);
        timer.current = null;
      }
      inFlight.current = 0;
    };
  }, []);

  const label = entries.length > 0 ? entries[entries.length - 1].label : null;
  const visible = entries.length > 0 || autoActive;
  const api = useMemo(() => ({ show, hide }), [show, hide]);

  return (
    <LoadingContext.Provider value={api}>
      {children}
      <FluxLoadingDock visible={visible} label={label} />
    </LoadingContext.Provider>
  );
}
