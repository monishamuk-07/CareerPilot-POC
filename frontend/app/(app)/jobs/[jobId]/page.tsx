import type { Metadata } from "next";
import { Suspense } from "react";

import { JobDetailView } from "@/components/jobs/job-detail";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Job details" };

export default function JobDetailPage() {
  return (
    <div className="mx-auto max-w-4xl">
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading job" />
          </div>
        }
      >
        <JobDetailView />
      </Suspense>
    </div>
  );
}
