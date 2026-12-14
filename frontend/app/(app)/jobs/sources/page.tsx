import type { Metadata } from "next";

import { BackLink } from "@/components/jobs/job-detail";
import { JobSourcesPanel } from "@/components/jobs/job-sources-panel";

export const metadata: Metadata = { title: "Job sources" };

export default function JobSourcesPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <BackLink />
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Job sources</h1>
        <p className="mt-1 text-sm text-slate-500">
          CareerPilot only uses official APIs and public job board feeds. It does not scrape job sites.
        </p>
      </div>
      <JobSourcesPanel />
    </div>
  );
}
