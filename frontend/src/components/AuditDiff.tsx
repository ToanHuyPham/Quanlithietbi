"use client";

import { Table, Typography } from "antd";

/** Đọc chuỗi JSON before_json/after_json của audit log thành object (an toàn với dữ liệu lỗi). */
export function parseJsonObject(raw: string | null): Record<string, unknown> {
  if (!raw) return {};
  try {
    const value: unknown = JSON.parse(raw);
    return typeof value === "object" && value !== null && !Array.isArray(value)
      ? Object.fromEntries(Object.entries(value))
      : { value };
  } catch {
    return { value: raw };
  }
}

function show(value: unknown): string {
  if (value === undefined) return "—";
  if (value === null) return "null";
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

type Row = { key: string; before: unknown; after: unknown; changed: boolean };

/** Bảng so sánh trước/sau của một audit log; dòng có thay đổi được tô màu. */
export function AuditDiff({ before, after }: { before: string | null; after: string | null }) {
  const b = parseJsonObject(before);
  const a = parseJsonObject(after);
  const keys = Array.from(new Set([...Object.keys(b), ...Object.keys(a)]));
  const rows: Row[] = keys.map((key) => ({
    key,
    before: b[key],
    after: a[key],
    changed: JSON.stringify(b[key]) !== JSON.stringify(a[key]),
  }));

  if (rows.length === 0) return <Typography.Text type="secondary">Không có dữ liệu thay đổi</Typography.Text>;

  return (
    <Table<Row>
      size="small"
      pagination={false}
      rowKey="key"
      dataSource={rows}
      onRow={(row) => ({ style: row.changed ? { background: "#fffbe6" } : undefined })}
      columns={[
        { title: "Trường", dataIndex: "key", width: 180 },
        {
          title: "Trước",
          render: (_, row) => <Typography.Text delete={row.changed && row.before !== undefined}>{show(row.before)}</Typography.Text>,
        },
        {
          title: "Sau",
          render: (_, row) => <Typography.Text strong={row.changed}>{show(row.after)}</Typography.Text>,
        },
      ]}
    />
  );
}
