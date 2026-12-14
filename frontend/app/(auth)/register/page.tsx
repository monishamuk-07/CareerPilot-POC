import type { Metadata } from "next";

import { RegisterForm } from "@/components/auth/register-form";

export const metadata: Metadata = { title: "Create account" };

export default function RegisterPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Create your account</h1>
      <p className="mt-1.5 mb-6 text-sm text-slate-500">
        Start organising your job search with CareerPilot.
      </p>
      <RegisterForm />
    </>
  );
}
