"use client";

import { Briefcase, ClipboardList, FileSearch, FileText, IdCard, LayoutDashboard, LogOut, Sparkles, UserRound } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/auth/auth-provider";
import { Logo } from "@/components/brand/logo";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/resumes", label: "Resumes", icon: FileText },
  { href: "/candidate-profile", label: "Career profile", icon: IdCard },
  { href: "/jobs", label: "Jobs", icon: Briefcase },
  { href: "/matches", label: "Matches", icon: Sparkles },
  { href: "/ats", label: "ATS check", icon: FileSearch },
  { href: "/applications", label: "Applications", icon: ClipboardList },
  { href: "/profile", label: "Account", icon: UserRound },
] as const;

function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppHeader() {
  const pathname = usePathname();
  const { user, logout } = useAuth();
  const [signingOut, setSigningOut] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mobileNav = useRef<HTMLElement>(null);

  // The narrow-screen row scrolls sideways: keep the current page's link in view.
  useEffect(() => {
    const active = mobileNav.current?.querySelector<HTMLElement>('[aria-current="page"]');
    active?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [pathname]);

  async function handleLogout() {
    setSigningOut(true);
    setError(null);
    try {
      await logout();
    } catch {
      setError("Sign-out failed. Please try again.");
      setSigningOut(false);
    }
  }

  return (
    <header className="sticky top-0 z-10 border-b border-slate-200/80 bg-white/85 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <div className="flex items-center gap-6">
          <Logo href="/dashboard" />
          {/* Eight labelled links need about 1,150px: the full bar from xl up, the scrolling row below. */}
          <nav aria-label="Main" className="hidden items-center gap-1 xl:flex">
            {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
              const active = isActive(pathname, href);
              return (
                <Link
                  key={href}
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "inline-flex items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                    active
                      ? "bg-blue-50 text-blue-700"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
                  )}
                >
                  <Icon className="size-4" aria-hidden />
                  {label}
                </Link>
              );
            })}
          </nav>
        </div>
        <div className="flex items-center gap-3">
          {error && (
            <span role="alert" className="hidden text-xs font-medium text-red-600 md:inline">
              {error}
            </span>
          )}
          <span className="hidden max-w-48 truncate text-sm text-slate-500 2xl:inline">
            {user.email}
          </span>
          <Button variant="secondary" onClick={handleLogout} loading={signingOut} className="h-9">
            {!signingOut && <LogOut className="size-4" aria-hidden />}
            Sign out
          </Button>
        </div>
      </div>
      <nav ref={mobileNav} aria-label="Main mobile" className="flex gap-1 overflow-x-auto border-t border-slate-100 px-4 py-2 xl:hidden">
        {NAV_ITEMS.map(({ href, label }) => (
          <Link
            key={href}
            href={href}
            aria-current={isActive(pathname, href) ? "page" : undefined}
            className={cn(
              "flex-1 shrink-0 whitespace-nowrap rounded-lg px-3 py-2 text-center text-sm font-medium",
              isActive(pathname, href) ? "bg-blue-50 text-blue-700" : "text-slate-600",
            )}
          >
            {label}
          </Link>
        ))}
      </nav>
    </header>
  );
}
