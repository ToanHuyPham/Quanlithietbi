"use client";

import type { ReactNode } from "react";

import { RoleGate } from "@/components/RoleGate";

export default function MeLayout({ children }: { children: ReactNode }) {
  return <RoleGate role="USER">{children}</RoleGate>;
}
