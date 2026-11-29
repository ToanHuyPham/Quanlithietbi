"use client";

import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import { useSession } from "./useSession";

export const ME_QUERY_KEY = ["me"] as const;

export async function fetchMe() {
  return unwrap(api.GET("/api/v1/auth/me"));
}

/** Thông tin tài khoản đang đăng nhập (GET /auth/me). */
export function useMe() {
  const session = useSession();
  return useQuery({ queryKey: ME_QUERY_KEY, queryFn: fetchMe, enabled: session !== null });
}

/** Trang chủ theo vai trò. */
export function homePath(role: string): string {
  return role === "ADMIN" ? "/admin/dashboard" : "/me/devices";
}
