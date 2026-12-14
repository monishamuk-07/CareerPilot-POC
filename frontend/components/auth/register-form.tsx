"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ChangeEvent, type FormEvent } from "react";

import { PasswordChecklist } from "@/components/auth/password-checklist";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/text-field";
import { ApiError } from "@/lib/api-client";
import { registerAccount } from "@/lib/auth-api";
import { validateEmail, validateFullName, validateNewPassword } from "@/lib/validation";

type Field = "full_name" | "email" | "password" | "confirm_password";
type FieldErrors = Partial<Record<Field, string>>;

export function RegisterForm() {
  const router = useRouter();
  const [values, setValues] = useState<Record<Field, string>>({
    full_name: "",
    email: "",
    password: "",
    confirm_password: "",
  });
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function update(field: Field) {
    return (event: ChangeEvent<HTMLInputElement>) =>
      setValues((current) => ({ ...current, [field]: event.target.value }));
  }

  function validate(): FieldErrors {
    return {
      full_name: validateFullName(values.full_name),
      email: validateEmail(values.email),
      password: validateNewPassword(values.password),
      confirm_password:
        values.confirm_password === values.password ? undefined : "Passwords do not match",
    };
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors = validate();
    setFieldErrors(errors);
    setFormError(null);
    if (Object.values(errors).some(Boolean)) return;

    setSubmitting(true);
    try {
      await registerAccount({
        full_name: values.full_name.trim(),
        email: values.email.trim(),
        password: values.password,
      });
      router.replace("/dashboard");
    } catch (error) {
      if (error instanceof ApiError) {
        setFieldErrors(error.fieldErrors);
        setFormError(error.message);
      } else {
        setFormError("Something went wrong. Please try again.");
      }
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5">
      {formError && <Alert tone="error">{formError}</Alert>}
      <TextField
        label="Full name"
        name="full_name"
        autoComplete="name"
        value={values.full_name}
        onChange={update("full_name")}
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
        value={values.email}
        onChange={update("email")}
        error={fieldErrors.email}
        required
      />
      <TextField
        label="Password"
        type="password"
        name="password"
        autoComplete="new-password"
        value={values.password}
        onChange={update("password")}
        error={fieldErrors.password}
        hint={<PasswordChecklist password={values.password} />}
        maxLength={128}
        required
      />
      <TextField
        label="Confirm password"
        type="password"
        name="confirm_password"
        autoComplete="new-password"
        value={values.confirm_password}
        onChange={update("confirm_password")}
        error={fieldErrors.confirm_password}
        maxLength={128}
        required
      />
      <Button type="submit" loading={submitting} className="w-full">
        {submitting ? "Creating account…" : "Create account"}
      </Button>
      <p className="text-center text-sm text-slate-500">
        Already have an account?{" "}
        <Link href="/login" className="font-semibold text-blue-600 hover:text-blue-700">
          Sign in
        </Link>
      </p>
    </form>
  );
}
