"use client";

import { useCallback } from "react";

import { api } from "@/api/client";
import { getSession, setSession } from "@/lib/session";

/** Đăng xuất phiên của tab này (thu hồi refresh token ở backend rồi xóa sessionStorage). */
export function useLogout() {
  return useCallback(async () => {
    const session = getSession();
    if (session) {
      try {
        await api.POST("/api/v1/auth/logout", { body: { refresh_token: session.refreshToken, all_sessions: false } });
      } catch {
        // Lỗi mạng khi đăng xuất không quan trọng: vẫn xóa phiên ở trình duyệt
      }
    }
    setSession(null);
  }, []);
}
