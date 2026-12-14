import { Compass } from "lucide-react";
import Link from "next/link";

export function Logo({ href = "/" }: { href?: string }) {
  return (
    <Link
      href={href}
      className="inline-flex items-center gap-2 rounded-md font-semibold tracking-tight text-slate-900 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/25"
    >
      <span className="flex size-8 items-center justify-center rounded-lg bg-gradient-to-br from-blue-600 to-violet-600 text-white shadow-sm">
        <Compass className="size-4.5" aria-hidden />
      </span>
      CareerPilot
    </Link>
  );
}
