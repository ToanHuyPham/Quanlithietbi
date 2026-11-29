"use client";

import { useSyncExternalStore } from "react";

import { getSession, subscribeSession, type Session } from "@/lib/session";

/** Phiên đăng nhập của tab hiện tại; tự cập nhật khi đăng nhập/đăng xuất/refresh. */
export function useSession(): Session | null {
  return useSyncExternalStore(subscribeSession, getSession, () => null);
}

const noopSubscribe = () => () => {};

/** false khi đang render trên server / lúc hydrate, true khi đã chạy trong trình duyệt. */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false,
  );
}
