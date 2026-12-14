import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <section
      className={cn("rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm", className)}
    >
      {children}
    </section>
  );
}

export function CardHeader({ title, description }: { title: string; description?: ReactNode }) {
  return (
    <header className="mb-5">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
    </header>
  );
}
