"use client";

import { Space, Tag } from "antd";

import { useNow } from "@/hooks/useNow";
import { daysUntil, formatDate } from "@/lib/format";

/** Ngày hết bảo hành + nhãn cảnh báo nếu sắp/đã hết hạn. */
export function WarrantyTag({ value }: { value: string | null }) {
  const now = useNow();
  if (!value) return <>—</>;
  const days = daysUntil(value, now);
  let tag = null;
  if (days < 0) tag = <Tag color="red">Đã hết hạn</Tag>;
  else if (days <= 7) tag = <Tag color="volcano">Còn {days} ngày</Tag>;
  else if (days <= 30) tag = <Tag color="orange">Còn {days} ngày</Tag>;
  else if (days <= 90) tag = <Tag color="gold">Còn {days} ngày</Tag>;
  return (
    <Space size={4}>
      <span>{formatDate(value)}</span>
      {tag}
    </Space>
  );
}
