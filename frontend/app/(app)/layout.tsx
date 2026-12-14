import type { ReactNode } from "react";

import { AppHeader } from "@/components/app/app-header";
import { AuthProvider } from "@/components/auth/auth-provider";

/** Layout for signed-in pages. AuthProvider verifies the session with the backend. */
export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <AppHeader />
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 sm:py-10">{children}</main>
    </AuthProvider>
  );
}
