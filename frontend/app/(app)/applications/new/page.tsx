import type { Metadata } from "next";
import { Suspense } from "react";

import { NewApplicationForm } from "@/components/applications/new-application-form";
import { Spinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "New application" };

export default function NewApplicationPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Track an application</h1>
        <p className="mt-1 text-sm text-slate-500">
          Choose a saved job or paste a job description. Tracking a job never applies to it: you apply yourself.
        </p>
      </div>
      <Suspense fallback={<Spinner className="size-5 text-blue-600" label="Loading" />}>
        <NewApplicationForm />
      </Suspense>
    </div>
  );
}
