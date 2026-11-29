"use client";

import { DownloadOutlined, EyeOutlined, FileOutlined } from "@ant-design/icons";
import { Button, Space, Typography } from "antd";
import { useState } from "react";

import type { Attachment } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { openAttachment } from "@/lib/download";
import { formatFileSize } from "@/lib/format";

/**
 * Danh sách tệp đính kèm với nút Xem / Tải (gọi fetch có token -> blob).
 * `compact`: tên tệp rút gọn + nút chỉ có icon, dùng trong bảng.
 */
export function AttachmentLinks({ attachments, compact = false }: { attachments: Attachment[]; compact?: boolean }) {
  const handleError = useApiError();
  const [busy, setBusy] = useState<string | null>(null);

  async function run(attachment: Attachment, mode: "view" | "download") {
    setBusy(`${attachment.id}-${mode}`);
    try {
      await openAttachment(attachment, mode);
    } catch (error) {
      handleError(error);
    } finally {
      setBusy(null);
    }
  }

  if (attachments.length === 0) return <Typography.Text type="secondary">Không có tệp</Typography.Text>;

  return (
    <Space direction="vertical" size={4}>
      {attachments.map((a) => (
        <Space key={a.id} size={compact ? 4 : 8} wrap={!compact}>
          <FileOutlined />
          <Typography.Text
            ellipsis={compact ? { tooltip: a.original_filename } : false}
            style={compact ? { maxWidth: 150 } : undefined}
          >
            {a.original_filename}
          </Typography.Text>
          {compact ? null : <Typography.Text type="secondary">({formatFileSize(a.file_size)})</Typography.Text>}
          <Button
            size="small"
            icon={<EyeOutlined />}
            title="Xem"
            loading={busy === `${a.id}-view`}
            onClick={() => void run(a, "view")}
          >
            {compact ? null : "Xem"}
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            title="Tải về"
            loading={busy === `${a.id}-download`}
            onClick={() => void run(a, "download")}
          >
            {compact ? null : "Tải"}
          </Button>
        </Space>
      ))}
    </Space>
  );
}
