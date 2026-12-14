import { Plus, Radio } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { JobSearch } from "@/components/jobs/job-search";
import { buttonClasses } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Jobs" };

export default function JobsPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Jobs</h1>
          <p className="mt-1 text-sm text-slate-500">
            Listings from official job board APIs and the jobs you add yourself. Each card shows where it came from.
          </p>
        </div>
        <div className="flex gap-2">
          <Link href="/jobs/sources" className={buttonClasses("ghost", "h-10")}>
            <Radio className="size-4" aria-hidden />
            Sources
          </Link>
          <Link href="/jobs/new" className={buttonClasses("primary", "h-10")}>
            <Plus className="size-4" aria-hidden />
            Add a job
          </Link>
        </div>
      </div>
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading jobs" />
          </div>
        }
      >
        <JobSearch />
      </Suspense>
    </div>
  );
}
