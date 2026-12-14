import { Suspense, type ReactNode } from "react";

import { AppHeader } from "@/components/app/app-header";
import { AuthProvider } from "@/components/auth/auth-provider";
import { FullPageSpinner } from "@/components/ui/spinner";

/**
 * Layout for signed-in pages. AuthProvider verifies the session with the backend.
 *
 * AuthProvider reads the pathname, which on routes with a runtime param
 * (e.g. /jobs/[jobId]) is only known at request time, so it sits inside a
 * Suspense boundary that shows the same spinner it renders while loading.
 */
export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<FullPageSpinner label="Loading your account" />}>
      <AuthProvider>
        <AppHeader />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 sm:py-10">{children}</main>
      </AuthProvider>
    </Suspense>
  );
}
