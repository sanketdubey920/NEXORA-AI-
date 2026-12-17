"use client";

import React from "react";

export function NexoraLogo({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  const dim = size === "sm" ? "h-7 w-7" : size === "lg" ? "h-12 w-12" : "h-8 w-8";
  const iconDim = size === "sm" ? "h-3.5 w-3.5" : size === "lg" ? "h-6 w-6" : "h-4 w-4";

  return (
    <div
      className={`relative flex ${dim} shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-slate-900 via-indigo-950 to-indigo-700 text-white shadow-sm ring-1 ring-white/15 dark:from-indigo-500 dark:via-indigo-600 dark:to-violet-600`}
    >
      <svg
        viewBox="0 0 24 24"
        className={iconDim}
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M5 19V5l14 14V5" />
        <circle cx="5" cy="5" r="1.5" fill="currentColor" />
        <circle cx="19" cy="19" r="1.5" fill="currentColor" />
      </svg>
    </div>
  );
}
