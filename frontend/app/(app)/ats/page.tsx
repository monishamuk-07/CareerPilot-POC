import type { Metadata } from "next";

import { AtsWorkspace } from "@/components/ats/ats-workspace";

export const metadata: Metadata = { title: "ATS check" };

export default function AtsPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">ATS resume check</h1>
        <p className="mt-1 text-sm text-slate-500">
          See how well your resume&apos;s text covers a job description: keywords, skills, experience, responsibilities,
          and structure. The result is CareerPilot&apos;s independent estimate, not the score of any employer&apos;s
          applicant tracking system.
        </p>
      </div>
      <AtsWorkspace />
    </div>
  );
}
