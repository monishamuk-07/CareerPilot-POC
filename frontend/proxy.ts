import { NextResponse, type NextRequest } from "next/server";

/** Name of the HttpOnly cookie set by the FastAPI backend. */
const ACCESS_COOKIE = "cp_access";

/**
 * Optimistic route protection.
 *
 * Only checks that a session cookie exists, which avoids rendering private
 * pages for signed-out visitors. The backend remains the source of truth: every
 * page also calls /api/v1/auth/me, and an invalid or revoked session is
 * redirected to /login there.
 */
export function proxy(request: NextRequest) {
  if (request.cookies.has(ACCESS_COOKIE)) {
    return NextResponse.next();
  }
  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set("next", request.nextUrl.pathname);
  return NextResponse.redirect(loginUrl);
}

export const config = {
  matcher: ["/dashboard/:path*", "/profile/:path*", "/resumes/:path*", "/candidate-profile/:path*", "/jobs/:path*", "/matches/:path*", "/ats/:path*", "/applications/:path*"],
};
