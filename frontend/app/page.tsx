import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { Logo } from "@/components/brand/logo";
import { buttonClasses } from "@/components/ui/button";

/** Entry page. The full marketing landing page is planned for the frontend phase. */
export default function Home() {
  return (
    <div className="relative flex flex-1 flex-col">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[28rem] bg-gradient-to-b from-blue-100/70 via-violet-50/60 to-transparent"
      />
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-5 sm:px-6">
        <Logo />
        <Link href="/login" className={buttonClasses("ghost", "h-10")}>
          Sign in
        </Link>
      </header>
      <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col items-center justify-center px-6 pb-24 text-center">
        <h1 className="text-4xl font-semibold tracking-tight text-slate-900 sm:text-5xl">
          Your career,{" "}
          <span className="bg-gradient-to-r from-blue-600 to-violet-600 bg-clip-text text-transparent">
            navigated with AI
          </span>
        </h1>
        <p className="mt-5 max-w-xl text-lg leading-8 text-slate-600">
          CareerPilot helps you understand your resume, find relevant roles, and manage your
          applications in one place.
        </p>
        <div className="mt-8 flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
          <Link href="/register" className={buttonClasses("primary", "px-6")}>
            Create an account
            <ArrowRight className="size-4" aria-hidden />
          </Link>
          <Link href="/login" className={buttonClasses("secondary", "px-6")}>
            Sign in
          </Link>
        </div>
      </main>
    </div>
  );
}
