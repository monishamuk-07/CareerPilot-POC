"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FullPageSpinner } from "@/components/ui/spinner";
import { ApiError } from "@/lib/api-client";
import { getCurrentUser, logout as logoutRequest } from "@/lib/auth-api";
import type { User } from "@/types/user";

interface AuthContextValue {
  user: User;
  setUser: (user: User) => void;
  /** Ends the session on the server, then leaves the protected area. */
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * Loads the signed-in user from the backend before rendering protected pages.
 * A missing, expired, or revoked session sends the visitor to /login.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getCurrentUser()
      .then((currentUser) => {
        if (!cancelled) setUser(currentUser);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) {
          router.replace(`/login?next=${encodeURIComponent(pathname)}`);
          return;
        }
        setLoadError(error instanceof ApiError ? error.message : "Could not load your account.");
      });
    return () => {
      cancelled = true;
    };
    // Re-run only on explicit retry; navigation inside the area keeps the loaded user.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  const logout = useCallback(async () => {
    try {
      await logoutRequest();
    } catch (error) {
      // 401 means the session was already gone, which is the goal of logging out.
      if (!(error instanceof ApiError && error.status === 401)) throw error;
    }
    router.replace("/login");
    router.refresh();
  }, [router]);

  const value = useMemo<AuthContextValue | null>(
    () => (user ? { user, setUser, logout } : null),
    [user, logout],
  );

  if (loadError) {
    return (
      <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-4 px-6 py-16">
        <Alert tone="error">{loadError}</Alert>
        <Button
          variant="secondary"
          onClick={() => {
            setLoadError(null);
            setAttempt((count) => count + 1);
          }}
        >
          Try again
        </Button>
      </div>
    );
  }

  if (!value) return <FullPageSpinner label="Loading your account" />;

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}
