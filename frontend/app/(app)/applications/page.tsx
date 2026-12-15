import type { Metadata } from "next";

import { ApplicationDashboard } from "@/components/applications/application-dashboard";

export const metadata: Metadata = { title: "Applications" };

export default function ApplicationsPage() {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Applications</h1>
        <p className="mt-1 text-sm text-slate-500">
          Track where each application stands, and prepare cover letters, outreach messages and interview answers from
          the verified facts in your career profile.
        </p>
      </div>
      <ApplicationDashboard />
    </div>
  );
}
