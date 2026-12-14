/**
 * Client-side validation that mirrors the backend rules
 * (backend/app/schemas/validators.py). The backend still validates everything;
 * these checks only give faster feedback.
 */

export const PASSWORD_MIN_LENGTH = 10;
export const PASSWORD_MAX_LENGTH = 128;
export const FULL_NAME_MAX_LENGTH = 120;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export interface PasswordRule {
  id: string;
  label: string;
  error: string;
  test: (password: string) => boolean;
}

export const PASSWORD_RULES: PasswordRule[] = [
  {
    id: "length",
    label: `At least ${PASSWORD_MIN_LENGTH} characters`,
    error: `Password must be at least ${PASSWORD_MIN_LENGTH} characters long`,
    test: (p) => p.length >= PASSWORD_MIN_LENGTH,
  },
  {
    id: "letter",
    label: "Contains a letter",
    error: "Password must contain at least one letter",
    test: (p) => /\p{L}/u.test(p),
  },
  {
    id: "number",
    label: "Contains a number",
    error: "Password must contain at least one number",
    test: (p) => /\d/.test(p),
  },
];

export function validateEmail(email: string): string | undefined {
  const value = email.trim();
  if (!value) return "Email is required";
  if (!EMAIL_PATTERN.test(value)) return "Enter a valid email address";
  return undefined;
}

export function validateFullName(name: string): string | undefined {
  const value = name.trim();
  if (!value) return "Full name is required";
  if (value.length > FULL_NAME_MAX_LENGTH) {
    return `Full name must be at most ${FULL_NAME_MAX_LENGTH} characters`;
  }
  return undefined;
}

export function validateNewPassword(password: string): string | undefined {
  if (!password) return "Password is required";
  if (password.length > PASSWORD_MAX_LENGTH) {
    return `Password must be at most ${PASSWORD_MAX_LENGTH} characters`;
  }
  const failed = PASSWORD_RULES.find((rule) => !rule.test(password));
  if (failed) return failed.error;
  if (new Set(password).size < 4) return "Password is too simple";
  return undefined;
}

/** Only allow same-site relative paths as post-login destinations (prevents open redirects). */
export function safeRedirectPath(candidate: string | null, fallback = "/dashboard"): string {
  if (!candidate || !candidate.startsWith("/") || candidate.startsWith("//") || candidate.includes("\\")) {
    return fallback;
  }
  return candidate;
}
