import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginForm } from "@/components/auth/login-form";
import { FullPageSpinner } from "@/components/ui/spinner";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Welcome back</h1>
      <p className="mt-1.5 mb-6 text-sm text-slate-500">Sign in to continue to CareerPilot.</p>
      {/* LoginForm reads ?next= via useSearchParams, which needs a Suspense boundary. */}
      <Suspense fallback={<FullPageSpinner />}>
        <LoginForm />
      </Suspense>
    </>
  );
}
