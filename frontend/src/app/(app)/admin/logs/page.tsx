"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { Button, Card, DatePicker, Empty, Input, Select, Space, Table, Tabs, Tag, Typography } from "antd";
import type { Dayjs } from "dayjs";
import { useState } from "react";

import { api, unwrapCursor } from "@/api/client";
import { QK, useUserMap } from "@/api/hooks";
import type { AuditLog, AuthLog } from "@/api/types";
import { AuditDiff } from "@/components/AuditDiff";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { formatDateTime } from "@/lib/format";
import { AUTH_EVENT, labelOf } from "@/lib/labels";

type Range = [Dayjs | null, Dayjs | null] | null;

function rangeToQuery(range: Range) {
  return {
    date_from: range?.[0] ? range[0].startOf("day").toISOString() : null,
    date_to: range?.[1] ? range[1].endOf("day").toISOString() : null,
  };
}

const ENTITY_TYPES = [
  { value: "device", label: "Thiết bị" },
  { value: "assignment", label: "Cấp phát / thu hồi" },
  { value: "handover_report", label: "Biên bản bàn giao" },
  { value: "request", label: "Yêu cầu" },
  { value: "stock_item", label: "Kho vật tư" },
  { value: "device_model", label: "Model" },
  { value: "category", label: "Danh mục" },
  { value: "user", label: "Tài khoản" },
];

function AuthLogTab() {
  const [username, setUsername] = useState("");
  const [eventType, setEventType] = useState<string | undefined>();
  const [range, setRange] = useState<Range>(null);
  const filters = { username: username || null, event_type: eventType ?? null, ...rangeToQuery(range) };

  // Phân trang bằng cursor: mỗi lần "Tải thêm" gửi next_cursor của trang trước
  const logs = useInfiniteQuery({
    queryKey: [...QK.logs, "auth", filters],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrapCursor(api.GET("/api/v1/logs/auth", { params: { query: { ...filters, limit: 30, cursor: pageParam } } })),
    getNextPageParam: (last) => (last.meta.has_more ? (last.meta.next_cursor ?? null) : null),
  });
  const rows = logs.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <Space wrap style={{ marginBottom: 16 }}>
        <Input.Search allowClear placeholder="Username" style={{ width: 200 }} onSearch={(v) => setUsername(v.trim())} />
        <Select
          allowClear
          placeholder="Loại sự kiện"
          style={{ width: 200 }}
          value={eventType}
          onChange={(v: string | undefined) => setEventType(v)}
          options={Object.entries(AUTH_EVENT).map(([value, l]) => ({ value, label: l.text }))}
        />
        <DatePicker.RangePicker format="DD/MM/YYYY" onChange={(value) => setRange(value)} />
        <RefreshButton onClick={() => logs.refetch()} loading={logs.isFetching && !logs.isFetchingNextPage} />
      </Space>
      <QueryState isPending={logs.isPending} isError={logs.isError} error={logs.error} onRetry={() => logs.refetch()}>
        <Table<AuthLog>
          rowKey="id"
          size="middle"
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: <Empty description="Không có nhật ký phù hợp" /> }}
          columns={[
            { title: "Thời gian", dataIndex: "created_at", width: 150, render: (v: string) => formatDateTime(v) },
            { title: "Username", dataIndex: "username", width: 150 },
            {
              title: "Sự kiện",
              dataIndex: "event_type",
              width: 180,
              render: (v: string) => <Tag color={labelOf(AUTH_EVENT, v).color}>{labelOf(AUTH_EVENT, v).text}</Tag>,
            },
            { title: "IP", dataIndex: "ip_address", width: 140, render: (v: string | null) => v ?? "—" },
            { title: "Lý do", dataIndex: "reason", render: (v: string | null) => v ?? "—" },
            {
              title: "Trình duyệt",
              dataIndex: "user_agent",
              width: 260,
              render: (v: string | null) => (
                <Typography.Text type="secondary" ellipsis={{ tooltip: v }} style={{ maxWidth: 240, fontSize: 12 }}>
                  {v ?? "—"}
                </Typography.Text>
              ),
            },
          ]}
        />
        <LoadMore hasMore={logs.hasNextPage} loading={logs.isFetchingNextPage} onClick={() => logs.fetchNextPage()} count={rows.length} />
      </QueryState>
    </>
  );
}

function AuditLogTab() {
  const users = useUserMap(true);
  const [actorId, setActorId] = useState<string | undefined>();
  const [entityType, setEntityType] = useState<string | undefined>();
  const [range, setRange] = useState<Range>(null);
  const filters = { actor_id: actorId ?? null, entity_type: entityType ?? null, ...rangeToQuery(range) };

  const logs = useInfiniteQuery({
    queryKey: [...QK.logs, "audit", filters],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrapCursor(api.GET("/api/v1/logs/audit", { params: { query: { ...filters, limit: 30, cursor: pageParam } } })),
    getNextPageParam: (last) => (last.meta.has_more ? (last.meta.next_cursor ?? null) : null),
  });
  const rows = logs.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder="Người thực hiện"
          style={{ width: 220 }}
          value={actorId}
          onChange={(v: string | undefined) => setActorId(v)}
          options={Array.from(users.values()).map((u) => ({ value: u.id, label: `${u.full_name} (${u.username})` }))}
        />
        <Select
          allowClear
          placeholder="Đối tượng"
          style={{ width: 200 }}
          value={entityType}
          onChange={(v: string | undefined) => setEntityType(v)}
          options={ENTITY_TYPES}
        />
        <DatePicker.RangePicker format="DD/MM/YYYY" onChange={(value) => setRange(value)} />
        <RefreshButton onClick={() => logs.refetch()} loading={logs.isFetching && !logs.isFetchingNextPage} />
      </Space>
      <QueryState isPending={logs.isPending} isError={logs.isError} error={logs.error} onRetry={() => logs.refetch()}>
        <Table<AuditLog>
          rowKey="id"
          size="middle"
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: <Empty description="Không có nhật ký phù hợp" /> }}
          expandable={{
            // Bấm dấu + để xem diff trước / sau
            expandedRowRender: (log) => <AuditDiff before={log.before_json} after={log.after_json} />,
            rowExpandable: (log) => log.before_json !== null || log.after_json !== null,
          }}
          columns={[
            { title: "Thời gian", dataIndex: "created_at", width: 150, render: (v: string) => formatDateTime(v) },
            {
              title: "Người thực hiện",
              width: 200,
              render: (_, log) => (log.actor_id ? (users.get(log.actor_id)?.full_name ?? log.actor_id.slice(0, 8)) : "Hệ thống"),
            },
            { title: "Hành động", dataIndex: "action", width: 240, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
            {
              title: "Đối tượng",
              render: (_, log) => (
                <span>
                  {ENTITY_TYPES.find((e) => e.value === log.entity_type)?.label ?? log.entity_type}{" "}
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    #{log.entity_id.slice(0, 8)}
                  </Typography.Text>
                </span>
              ),
            },
          ]}
        />
        <LoadMore hasMore={logs.hasNextPage} loading={logs.isFetchingNextPage} onClick={() => logs.fetchNextPage()} count={rows.length} />
      </QueryState>
    </>
  );
}

function LoadMore({ hasMore, loading, onClick, count }: { hasMore: boolean; loading: boolean; onClick: () => unknown; count: number }) {
  return (
    <div style={{ textAlign: "center", marginTop: 16 }}>
      {hasMore ? (
        <Button loading={loading} onClick={() => void onClick()}>
          Tải thêm
        </Button>
      ) : (
        <Typography.Text type="secondary">{count > 0 ? `Đã hiển thị tất cả ${count} dòng` : null}</Typography.Text>
      )}
    </div>
  );
}

export default function AdminLogsPage() {
  return (
    <>
      <PageHeader title="Nhật ký" subtitle="Nhật ký đăng nhập và nhật ký thay đổi dữ liệu (chỉ đọc)" />
      <Card>
        <Tabs
          items={[
            { key: "auth", label: "Auth log", children: <AuthLogTab /> },
            { key: "audit", label: "Audit log", children: <AuditLogTab /> },
          ]}
        />
      </Card>
    </>
  );
}
