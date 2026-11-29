"use client";

import { createContext, useContext } from "react";

import type { Me } from "@/api/types";

export const CurrentUserContext = createContext<Me | null>(null);

/** Tài khoản đang đăng nhập. Chỉ dùng bên trong <RequireAuth>. */
export function useCurrentUser(): Me {
  const me = useContext(CurrentUserContext);
  if (!me) throw new Error("useCurrentUser() phải nằm trong <RequireAuth>");
  return me;
}
