/**
 * Minimal typed client for the CareerPilot API.
 *
 * - Requests go to /api/v1 on this origin; next.config.ts forwards them to FastAPI.
 * - The browser sends the HttpOnly session cookie automatically.
 * - State-changing requests echo the CSRF cookie in the X-CSRF-Token header.
 */

const API_BASE = "/api/v1";
const CSRF_COOKIE = "cp_csrf";
const CSRF_HEADER = "X-CSRF-Token";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

type HttpMethod = "GET" | "POST" | "PATCH" | "DELETE";

/** An API failure with a user-presentable message and optional per-field errors. */
export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: Record<string, string>;

  constructor(status: number, message: string, fieldErrors: Record<string, string> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

interface ValidationIssue {
  loc?: (string | number)[];
  msg?: string;
}

function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  const prefix = `${name}=`;
  const match = document.cookie.split("; ").find((part) => part.startsWith(prefix));
  return match ? decodeURIComponent(match.slice(prefix.length)) : undefined;
}

/** Strip Pydantic's "Value error, " prefix so messages read naturally. */
function cleanMessage(message: string): string {
  return message.replace(/^Value error, /, "");
}

function toApiError(status: number, payload: unknown): ApiError {
  const detail = (payload as { detail?: unknown } | null)?.detail;

  if (Array.isArray(detail)) {
    const fieldErrors: Record<string, string> = {};
    let formMessage: string | undefined;
    for (const issue of detail as ValidationIssue[]) {
      const field = issue.loc?.[issue.loc.length - 1];
      const message = cleanMessage(issue.msg ?? "Invalid value");
      if (typeof field === "string" && field !== "body") {
        fieldErrors[field] ??= message;
      } else {
        formMessage ??= message;
      }
    }
    return new ApiError(status, formMessage ?? "Please correct the highlighted fields.", fieldErrors);
  }

  if (typeof detail === "string") {
    return new ApiError(status, detail);
  }

  if (status >= 500) {
    return new ApiError(
      status,
      "The CareerPilot server is unavailable right now. Please try again shortly.",
    );
  }
  return new ApiError(status, "The request could not be completed.");
}

export async function apiRequest<T>(
  path: string,
  options: { method?: HttpMethod; body?: unknown } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (!SAFE_METHODS.has(method)) {
    const csrfToken = readCookie(CSRF_COOKIE);
    if (csrfToken) headers[CSRF_HEADER] = csrfToken;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Cannot reach CareerPilot. Check your connection and try again.");
  }

  if (response.status === 204) return undefined as T;

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) throw toApiError(response.status, payload);
  return payload as T;
}
