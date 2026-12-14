"use client";

import { ArrowRight, BadgeCheck, Briefcase, CalendarDays, FileUp, IdCard, Mail, Sparkles, UserRound } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { useAuth } from "@/components/auth/auth-provider";
import { buttonClasses } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";

const UPCOMING_FEATURES = [
  "ATS-readiness analysis",
  "Resume tailoring and application emails",
  "Application tracker",
];

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "long" }).format(new Date(iso));
}

function Detail({ icon, label, value }: { icon: ReactNode; label: string; value: ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
        {icon}
      </span>
      <div className="min-w-0">
        <dt className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
        <dd className="truncate text-sm font-medium text-slate-900">{value}</dd>
      </div>
    </div>
  );
}

export function DashboardOverview() {
  const { user } = useAuth();
  const firstName = user.full_name.split(" ")[0];

  return (
    <div className="space-y-8">
      <section className="rounded-2xl bg-gradient-to-r from-blue-600 to-violet-600 p-8 text-white shadow-md">
        <p className="text-sm font-medium text-blue-100">Dashboard</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">Welcome, {firstName}</h1>
        <p className="mt-2 max-w-xl text-sm text-blue-50/90">
          Upload your resume to build a structured career profile you can review and edit.
        </p>
      </section>

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader title="Your account" description="Details from your CareerPilot profile." />
          <dl className="grid gap-5 sm:grid-cols-2">
            <Detail icon={<UserRound className="size-4" aria-hidden />} label="Name" value={user.full_name} />
            <Detail icon={<Mail className="size-4" aria-hidden />} label="Email" value={user.email} />
            <Detail
              icon={<CalendarDays className="size-4" aria-hidden />}
              label="Member since"
              value={formatDate(user.created_at)}
            />
            <Detail
              icon={<BadgeCheck className="size-4" aria-hidden />}
              label="Status"
              value={user.is_active ? "Active" : "Inactive"}
            />
          </dl>
          <div className="mt-6 border-t border-slate-100 pt-5">
            <Link href="/profile" className={buttonClasses("secondary", "h-10")}>
              Edit profile
              <ArrowRight className="size-4" aria-hidden />
            </Link>
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title="Resume intelligence"
            description="Turn your resume into a profile you control."
          />
          <div className="flex flex-col gap-2">
            <Link href="/resumes" className={buttonClasses("primary", "h-10 justify-start")}>
              <FileUp className="size-4" aria-hidden />
              Upload a resume
            </Link>
            <Link href="/candidate-profile" className={buttonClasses("secondary", "h-10 justify-start")}>
              <IdCard className="size-4" aria-hidden />
              View career profile
            </Link>
            <Link href="/jobs" className={buttonClasses("secondary", "h-10 justify-start")}>
              <Briefcase className="size-4" aria-hidden />
              Browse jobs
            </Link>
            <Link href="/matches" className={buttonClasses("secondary", "h-10 justify-start")}>
              <Sparkles className="size-4" aria-hidden />
              See your job matches
            </Link>
          </div>
        </Card>

        <Card className="lg:col-span-5">
          <CardHeader
            title="Coming next"
            description="These features are planned and not available yet."
          />
          <ul className="space-y-2.5">
            {UPCOMING_FEATURES.map((feature) => (
              <li key={feature} className="flex items-center gap-2.5 text-sm text-slate-600">
                <span className="size-1.5 rounded-full bg-violet-400" aria-hidden />
                {feature}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
