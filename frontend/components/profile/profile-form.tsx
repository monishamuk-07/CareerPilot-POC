"use client";

import { useState, type FormEvent } from "react";

import { useAuth } from "@/components/auth/auth-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { updateProfile } from "@/lib/auth-api";
import { validateEmail, validateFullName } from "@/lib/validation";
import type { ProfileUpdateInput } from "@/types/user";

type Field = "full_name" | "email" | "current_password";
type FieldErrors = Partial<Record<Field, string>>;

export function ProfileForm() {
  const { user, setUser } = useAuth();
  const [fullName, setFullName] = useState(user.full_name);
  const [email, setEmail] = useState(user.email);
  const [currentPassword, setCurrentPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const trimmedName = fullName.trim().replace(/\s+/g, " ");
  const normalizedEmail = email.trim().toLowerCase();
  const nameChanged = trimmedName !== user.full_name;
  const emailChanged = normalizedEmail !== user.email;
  const hasChanges = nameChanged || emailChanged;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSuccess(null);
    setFormError(null);

    const errors: FieldErrors = {
      full_name: validateFullName(fullName),
      email: validateEmail(email),
      current_password:
        emailChanged && !currentPassword ? "Enter your current password to change your email" : undefined,
    };
    setFieldErrors(errors);
    if (Object.values(errors).some(Boolean) || !hasChanges) return;

    const changes: ProfileUpdateInput = {};
    if (nameChanged) changes.full_name = trimmedName;
    if (emailChanged) {
      changes.email = normalizedEmail;
      changes.current_password = currentPassword;
    }

    setSaving(true);
    try {
      const updated = await updateProfile(changes);
      setUser(updated);
      setFullName(updated.full_name);
      setEmail(updated.email);
      setCurrentPassword("");
      setSuccess("Your profile has been updated.");
    } catch (error) {
      if (error instanceof ApiError) {
        const errorsFromServer: FieldErrors = { ...error.fieldErrors };
        if (error.status === 403 && error.message.includes("password")) {
          errorsFromServer.current_password = error.message;
        } else if (error.status === 409) {
          errorsFromServer.email = error.message;
        }
        setFieldErrors(errorsFromServer);
        setFormError(error.message);
      } else {
        setFormError("Something went wrong. Please try again.");
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5">
      {formError && <Alert tone="error">{formError}</Alert>}
      {success && <Alert tone="success">{success}</Alert>}
      <TextField
        label="Full name"
        name="full_name"
        autoComplete="name"
        value={fullName}
        onChange={(event) => setFullName(event.target.value)}
        error={fieldErrors.full_name}
        maxLength={120}
        required
      />
      <TextField
        label="Email"
        type="email"
        name="email"
        autoComplete="email"
        inputMode="email"
        value={email}
        onChange={(event) => setEmail(event.target.value)}
        error={fieldErrors.email}
        required
      />
      {emailChanged && (
        <TextField
          label="Current password"
          type="password"
          name="current_password"
          autoComplete="current-password"
          value={currentPassword}
          onChange={(event) => setCurrentPassword(event.target.value)}
          error={fieldErrors.current_password}
          hint="Required to confirm a change of email address."
          required
        />
      )}
      <div className="flex justify-end">
        <Button type="submit" loading={saving} disabled={!hasChanges}>
          {saving ? "Saving…" : "Save changes"}
        </Button>
      </div>
    </form>
  );
}
