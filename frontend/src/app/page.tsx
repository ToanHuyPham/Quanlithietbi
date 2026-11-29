"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { FullPageSpin } from "@/components/FullPageSpin";
import { homePath, useMe } from "@/hooks/useMe";
import { useSession } from "@/hooks/useSession";

/** Trang gốc "/": chưa đăng nhập -> /login; đã đăng nhập -> trang chủ theo vai trò. */
export default function HomePage() {
  const session = useSession();
  const me = useMe();
  const router = useRouter();

  useEffect(() => {
    if (session === null) router.replace("/login");
    else if (me.data) router.replace(me.data.must_change_password ? "/change-password" : homePath(me.data.role));
    else if (me.isError) router.replace("/login");
  }, [session, me.data, me.isError, router]);

  return <FullPageSpin />;
}
