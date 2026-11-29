"use client";

import { useQueryClient } from "@tanstack/react-query";
import { App, type FormInstance } from "antd";
import { useRouter } from "next/navigation";
import { useCallback } from "react";

import { forceLogout } from "@/api/client";
import { describeError, validationFieldErrors } from "@/lib/errors";

export type HandleErrorOptions = {
  /** Form để gắn lỗi 422 vào từng ô nhập. */
  form?: FormInstance;
  /** Ghi đè thông báo cho mã lỗi cụ thể, ví dụ nói rõ "ai thắng" khi tranh chấp. */
  messages?: Partial<Record<string, string>>;
  /** Tải lại dữ liệu khi lỗi có hành động "refetch" (mặc định: invalidate mọi query). */
  onRefetch?: () => unknown;
  /** Nút "Tải lại" trong hộp thoại xung đột phiên bản (409 OPTIMISTIC_LOCK_CONFLICT). */
  onReload?: () => unknown;
};

/** Gắn lỗi 422 của backend vào từng ô nhập của form. Trả về true nếu có ô nào bị lỗi. */
export function applyFieldErrors(form: FormInstance, error: unknown): boolean {
  const fields = validationFieldErrors(error);
  if (fields.length > 0) form.setFields(fields);
  return fields.length > 0;
}

/**
 * Trả về hàm xử lý lỗi dùng chung: hiện thông báo tiếng Việt và làm hành động
 * tương ứng theo bảng ERROR_RULES trong src/lib/errors.ts.
 */
export function useApiError() {
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const router = useRouter();

  return useCallback(
    (error: unknown, options: HandleErrorOptions = {}) => {
      const rule = describeError(error);
      const text = options.messages?.[rule.code] ?? rule.message;

      switch (rule.action) {
        case "form": {
          if (options.form) applyFieldErrors(options.form, error);
          message.error(text);
          return;
        }
        case "conflict-dialog":
          modal.confirm({
            title: text,
            content: "Bản bạn đang xem đã cũ. Hãy tải lại dữ liệu mới nhất rồi thao tác lại.",
            okText: "Tải lại",
            cancelText: "Đóng",
            onOk: () => {
              void (options.onReload ? options.onReload() : queryClient.invalidateQueries());
            },
          });
          return;
        case "refetch":
          message.warning(text);
          void (options.onRefetch ? options.onRefetch() : queryClient.invalidateQueries());
          return;
        case "go-change-password":
          message.warning(text);
          router.replace("/change-password");
          return;
        case "go-login":
          forceLogout(text);
          return;
        default:
          message.error(text);
      }
    },
    [message, modal, queryClient, router],
  );
}
