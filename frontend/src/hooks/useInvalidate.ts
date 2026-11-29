"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

/** Làm mới (invalidate) một hoặc nhiều nhóm query sau thao tác ghi, ví dụ invalidate(QK.devices, QK.dashboard). */
export function useInvalidate() {
  const queryClient = useQueryClient();
  return useCallback(
    (...groups: ReadonlyArray<readonly string[]>) =>
      Promise.all(groups.map((queryKey) => queryClient.invalidateQueries({ queryKey }))),
    [queryClient],
  );
}
