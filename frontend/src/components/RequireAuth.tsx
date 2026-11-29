"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Button, Result } from "antd";
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useMe } from "@/hooks/useMe";
import { useSession } from "@/hooks/useSession";
import { CurrentUserContext } from "./CurrentUser";
import { FullPageSpin } from "./FullPageSpin";

/**
 * Cổng đăng nhập cho mọi trang bên trong app:
 * - chưa có phiên -> về /login
 * - must_change_password = true -> ép về /change-password
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const session = useSession();
  const me = useMe();
  const router = useRouter();
  const queryClient = useQueryClient();
  const mustChange = me.data?.must_change_password === true;

  useEffect(() => {
    if (session === null) {
      queryClient.clear(); // xóa dữ liệu của phiên cũ trước khi người khác đăng nhập ở tab này
      router.replace("/login");
    }
  }, [session, queryClient, router]);

  useEffect(() => {
    if (mustChange) router.replace("/change-password");
  }, [mustChange, router]);

  if (session === null || me.isPending || mustChange) return <FullPageSpin />;
  if (me.isError) {
    return (
      <Result
        status="error"
        title="Không tải được thông tin tài khoản"
        subTitle="Kiểm tra backend đã chạy ở NEXT_PUBLIC_API_URL chưa."
        extra={<Button onClick={() => void me.refetch()}>Thử lại</Button>}
      />
    );
  }
  return <CurrentUserContext.Provider value={me.data}>{children}</CurrentUserContext.Provider>;
}
