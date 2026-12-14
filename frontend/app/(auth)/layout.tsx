import type { ReactNode } from "react";

import { Logo } from "@/components/brand/logo";

/** Centered card layout shared by the sign-in and registration pages. */
export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="relative flex flex-1 flex-col items-center justify-center px-4 py-12">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-80 bg-gradient-to-b from-blue-100/70 via-violet-50/50 to-transparent"
      />
      <div className="mb-8">
        <Logo />
      </div>
      <main className="w-full max-w-md rounded-2xl border border-slate-200/80 bg-white p-8 shadow-lg shadow-slate-200/60">
        {children}
      </main>
    </div>
  );
}
