import type { Metadata } from "next";

import { BackLink } from "@/components/jobs/job-detail";
import { ManualJobForm } from "@/components/jobs/manual-job-form";

export const metadata: Metadata = { title: "Add a job" };

export default function NewJobPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <BackLink />
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Add a job</h1>
        <p className="mt-1 text-sm text-slate-500">
          Paste a job description you found elsewhere. It is visible only to you, and CareerPilot extracts skills
          and experience from the text without inventing anything that is not written there.
        </p>
      </div>
      <ManualJobForm />
    </div>
  );
}
