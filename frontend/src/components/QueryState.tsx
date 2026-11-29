"use client";

import { ReloadOutlined } from "@ant-design/icons";
import { Button, Empty, Result, Skeleton } from "antd";
import type { ReactNode } from "react";

import { describeError } from "@/lib/errors";

type Props = {
  isPending: boolean;
  isError: boolean;
  error?: unknown;
  onRetry: () => unknown;
  /** true khi đã tải xong nhưng không có dữ liệu */
  isEmpty?: boolean;
  emptyText?: string;
  skeletonRows?: number;
  children: ReactNode;
};

/** 3 trạng thái chuẩn cho mọi khối dữ liệu: đang tải (Skeleton), lỗi (Thử lại), rỗng (Empty). */
export function QueryState({
  isPending,
  isError,
  error,
  onRetry,
  isEmpty = false,
  emptyText = "Chưa có dữ liệu",
  skeletonRows = 6,
  children,
}: Props) {
  if (isPending) return <Skeleton active paragraph={{ rows: skeletonRows }} />;
  if (isError) {
    return (
      <Result
        status="warning"
        title="Không tải được dữ liệu"
        subTitle={describeError(error).message}
        extra={
          <Button icon={<ReloadOutlined />} onClick={() => void onRetry()}>
            Thử lại
          </Button>
        }
      />
    );
  }
  if (isEmpty) return <Empty description={emptyText} style={{ padding: 32 }} />;
  return children;
}

/** Nút "Làm mới" đặt cạnh tiêu đề danh sách. */
export function RefreshButton({ onClick, loading }: { onClick: () => unknown; loading?: boolean }) {
  return (
    <Button icon={<ReloadOutlined />} loading={loading} onClick={() => void onClick()}>
      Làm mới
    </Button>
  );
}
