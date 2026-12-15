import type { Metadata } from "next";
import { Suspense } from "react";

import { ApplicationWorkspace } from "@/components/applications/application-workspace";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Application" };

export default function ApplicationPage() {
  return (
    <div className="mx-auto max-w-6xl">
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner className="size-5 text-blue-600" label="Loading application" />
          </div>
        }
      >
        <ApplicationWorkspace />
      </Suspense>
    </div>
  );
}
