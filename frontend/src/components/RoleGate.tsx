"use client";

import { Button, Result } from "antd";
import Link from "next/link";
import type { ReactNode } from "react";

import { homePath } from "@/hooks/useMe";
import { useCurrentUser } from "./CurrentUser";

/**
 * Chỉ hiện nội dung cho đúng vai trò. Đây chỉ là trải nghiệm (UX):
 * bảo mật thật nằm ở backend (API trả 403 nếu sai quyền).
 */
export function RoleGate({ role, children }: { role: "ADMIN" | "USER"; children: ReactNode }) {
  const me = useCurrentUser();
  if (me.role !== role) {
    return (
      <Result
        status="403"
        title="403"
        subTitle="Bạn không có quyền truy cập trang này."
        extra={
          <Link href={homePath(me.role)}>
            <Button type="primary">Về trang của tôi</Button>
          </Link>
        }
      />
    );
  }
  return children;
}
