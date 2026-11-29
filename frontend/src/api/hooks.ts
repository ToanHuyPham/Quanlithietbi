"use client";

// Các truy vấn dùng chung ở nhiều màn hình. Quy ước queryKey: phần tử đầu là "nhóm"
// để sau mỗi thao tác ghi có thể invalidate cả nhóm (vd. ["devices"]).
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { api, unwrap, unwrapPage } from "./client";
import type { DeviceModel, Handover } from "./types";

export const QK = {
  devices: ["devices"] as const,
  device: (id: string) => ["devices", "detail", id] as const,
  assignments: ["assignments"] as const,
  handovers: ["handovers"] as const,
  models: ["models"] as const,
  users: ["users"] as const,
  directory: ["directory"] as const,
  requests: ["requests"] as const,
  dashboard: ["dashboard"] as const,
  logs: ["logs"] as const,
  stock: ["stock"] as const,
};

/** Tất cả model (kèm loại ASSET/CONSUMABLE và tồn kho vật tư). */
export function useModels() {
  return useQuery({
    queryKey: QK.models,
    queryFn: () => unwrap(api.GET("/api/v1/device-models")),
    staleTime: 60_000,
  });
}

export function useModelMap(): Map<string, DeviceModel> {
  const models = useModels();
  return useMemo(() => new Map((models.data ?? []).map((m) => [m.id, m])), [models.data]);
}

/** Danh bạ người dùng (mọi tài khoản đã xác thực đều gọi được). */
export function useDirectory() {
  return useQuery({
    queryKey: QK.directory,
    queryFn: () => unwrap(api.GET("/api/v1/users/directory")),
    staleTime: 60_000,
  });
}

export type UserBrief = { id: string; username: string; full_name: string };

/** id -> {username, full_name}. Admin lấy từ /users (gồm cả tài khoản bị khóa), User lấy từ danh bạ. */
export function useUserMap(isAdmin: boolean): Map<string, UserBrief> {
  const adminUsers = useQuery({
    queryKey: [...QK.users, "all"],
    queryFn: () => unwrapPage(api.GET("/api/v1/users", { params: { query: { page: 1, page_size: 100 } } })),
    enabled: isAdmin,
    staleTime: 30_000,
  });
  const directory = useQuery({
    queryKey: QK.directory,
    queryFn: () => unwrap(api.GET("/api/v1/users/directory")),
    enabled: !isAdmin,
    staleTime: 60_000,
  });
  return useMemo(() => {
    const list: UserBrief[] = isAdmin ? (adminUsers.data?.items ?? []) : (directory.data ?? []);
    return new Map(list.map((u) => [u.id, { id: u.id, username: u.username, full_name: u.full_name }]));
  }, [isAdmin, adminUsers.data, directory.data]);
}

/**
 * Tải TẤT CẢ biên bản bàn giao (gộp các trang, 100 bản/trang).
 * Cần vì backend chưa lọc biên bản theo thiết bị (xem docs/backend-gaps.md mục 2).
 */
export async function fetchAllHandovers(status?: string): Promise<Handover[]> {
  const all: Handover[] = [];
  for (let page = 1; page <= 20; page += 1) {
    const { items, meta } = await unwrapPage(
      api.GET("/api/v1/handovers", { params: { query: { page, page_size: 100, status: status ?? null } } }),
    );
    all.push(...items);
    if (page >= meta.total_pages) break;
  }
  return all;
}

export function useAllHandovers(enabled = true) {
  return useQuery({ queryKey: [...QK.handovers, "all"], queryFn: () => fetchAllHandovers(), enabled });
}
