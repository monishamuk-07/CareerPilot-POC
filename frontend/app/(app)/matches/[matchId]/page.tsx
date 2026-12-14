import type { Metadata } from "next";
import { Suspense } from "react";

import { MatchDetailView } from "@/components/matches/match-detail";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Match details" };

export default function MatchDetailPage() {
  return (
    <div className="mx-auto max-w-4xl">
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading match" />
          </div>
        }
      >
        <MatchDetailView />
      </Suspense>
    </div>
  );
}
