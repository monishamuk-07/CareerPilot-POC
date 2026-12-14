import type { Metadata } from "next";
import { Suspense } from "react";

import { AtsDetailView } from "@/components/ats/ats-detail";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "ATS analysis" };

export default function AtsAnalysisPage() {
  return (
    <div className="mx-auto max-w-4xl">
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading analysis" />
          </div>
        }
      >
        <AtsDetailView />
      </Suspense>
    </div>
  );
}
