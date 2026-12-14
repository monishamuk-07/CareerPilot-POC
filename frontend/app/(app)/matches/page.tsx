import type { Metadata } from "next";
import { Suspense } from "react";

import { MatchDashboard } from "@/components/matches/match-dashboard";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Job matches" };

export default function MatchesPage() {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Job matches</h1>
        <p className="mt-1 text-sm text-slate-500">
          Active jobs ranked by how well they fit your profile, with the reasons for each score. Scores are relevance
          estimates, not the chance of being hired.
        </p>
      </div>
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading matches" />
          </div>
        }
      >
        <MatchDashboard />
      </Suspense>
    </div>
  );
}
