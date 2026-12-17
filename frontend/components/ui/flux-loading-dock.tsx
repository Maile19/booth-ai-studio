"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";

import {
  ProgressiveFluxLoader,
  type ProgressiveFluxPhase,
} from "@/components/ui/progressive-flux-loader";

const DEFAULT_PHASES: ProgressiveFluxPhase[] = [
  { at: 0, label: "memuat" },
  { at: 30, label: "memuat data" },
  { at: 60, label: "menyiapkan tampilan" },
  { at: 85, label: "hampir selesai" },
  { at: 100, label: "selesai" },
];

/**
 * Floating bottom-center loading dock. Pure indicator: pointer events pass
 * through, and the inner progressbar carries the accessible progress.
 */
export function FluxLoadingDock({
  visible,
  label,
}: {
  visible: boolean;
  label: string | null;
}) {
  const reduce = !!useReducedMotion();
  const phases = label ? [{ at: 0, label }] : DEFAULT_PHASES;

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-6 z-[90] flex justify-center px-4">
      <AnimatePresence>
        {visible && (
          <motion.div
            initial={reduce ? { opacity: 0 } : { opacity: 0, y: 24, scale: 0.96 }}
            animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0, scale: 1 }}
            exit={reduce ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.98 }}
            transition={{ duration: 0.25, ease: "easeOut" }}
            className="w-full max-w-sm rounded-2xl border border-white/10 bg-[#0B0E18]/95 px-5 pb-4 pt-2 shadow-[0_24px_80px_rgba(0,0,0,0.5)] backdrop-blur-xl"
          >
            <ProgressiveFluxLoader
              phases={phases}
              className="gap-3"
              barClassName="h-3"
              textClassName="text-base sm:text-lg"
            />
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
