import type { Metadata } from "next";

import { ProfileForm } from "@/components/profile/profile-form";
import { Card, CardHeader } from "@/components/ui/card";

export const metadata: Metadata = { title: "Account" };

export default function ProfilePage() {
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Account</h1>
        <p className="mt-1 text-sm text-slate-500">Manage your account details.</p>
      </div>
      <Card>
        <CardHeader
          title="Personal information"
          description="Your name and the email address you sign in with."
        />
        <ProfileForm />
      </Card>
    </div>
  );
}
