import { apiRequest } from "@/lib/api-client";
import type { LoginInput, ProfileUpdateInput, RegisterInput, User } from "@/types/user";

/** Typed wrappers around the authentication and profile endpoints. */

export function registerAccount(input: RegisterInput): Promise<User> {
  return apiRequest<User>("/auth/register", { method: "POST", body: input });
}

export function login(input: LoginInput): Promise<User> {
  return apiRequest<User>("/auth/login", { method: "POST", body: input });
}

export function logout(): Promise<void> {
  return apiRequest<void>("/auth/logout", { method: "POST" });
}

export function getCurrentUser(): Promise<User> {
  return apiRequest<User>("/auth/me");
}

export function updateProfile(input: ProfileUpdateInput): Promise<User> {
  return apiRequest<User>("/users/me", { method: "PATCH", body: input });
}
