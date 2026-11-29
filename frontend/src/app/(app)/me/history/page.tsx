"use client";

import { useQuery } from "@tanstack/react-query";
import { Card, Empty, Space, Table, Tabs, Tag, Typography } from "antd";

import { api, unwrapPage } from "@/api/client";
import { QK, useAllHandovers, useUserMap } from "@/api/hooks";
import type { Assignment, Handover } from "@/api/types";
import { AttachmentLinks } from "@/components/AttachmentLinks";
import { useCurrentUser } from "@/components/CurrentUser";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { formatDateTime } from "@/lib/format";
import { HANDOVER_STATUS, HANDOVER_TYPE, labelOf } from "@/lib/labels";

/** Lịch sử bàn giao của tôi: biên bản tôi gửi/nhận + các lần tôi giữ thiết bị. */
export default function MyHistoryPage() {
  const me = useCurrentUser();
  const users = useUserMap(false);
  const handovers = useAllHandovers(); // User: backend chỉ trả biên bản mình là người giao/nhận
  const assignments = useQuery({
    queryKey: [...QK.assignments, "mine"],
    queryFn: () => unwrapPage(api.GET("/api/v1/assignments", { params: { query: { page_size: 100 } } })),
  });

  // Biên bản không kèm tên thiết bị -> lấy từ assignment (docs/backend-gaps.md mục 1)
  const assignmentMap = new Map((assignments.data?.items ?? []).map((a) => [a.id, a]));
  function deviceOf(h: Handover): string {
    const a = assignmentMap.get(h.new_assignment_id) ?? assignmentMap.get(h.closed_assignment_id);
    return a?.device_asset_tag ? `${a.device_asset_tag} · ${a.device_name ?? ""}` : h.device_id.slice(0, 8);
  }
  function personOf(id: string): string {
    if (id === me.id) return "Tôi";
    return users.get(id)?.full_name ?? "Người dùng khác";
  }

  const myHoldings = (assignments.data?.items ?? []).filter((a) => a.assigned_to_user_id === me.id && a.device_id);

  function refresh() {
    void handovers.refetch();
    void assignments.refetch();
  }

  return (
    <>
      <PageHeader
        title="Lịch sử bàn giao"
        extra={<RefreshButton onClick={refresh} loading={handovers.isFetching || assignments.isFetching} />}
      />
      <Card>
        <QueryState
          isPending={handovers.isPending || assignments.isPending}
          isError={handovers.isError || assignments.isError}
          error={handovers.error ?? assignments.error}
          onRetry={refresh}
        >
          <Tabs
            items={[
              {
                key: "reports",
                label: `Biên bản (${handovers.data?.length ?? 0})`,
                children: (
                  <Table<Handover>
                    rowKey="id"
                    dataSource={handovers.data ?? []}
                    pagination={{ pageSize: 10 }}
                    locale={{ emptyText: <Empty description="Bạn chưa có biên bản bàn giao nào" /> }}
                    columns={[
                      { title: "Ngày", dataIndex: "created_at", width: 140, render: (v: string) => formatDateTime(v) },
                      { title: "Thiết bị", render: (_, h) => deviceOf(h) },
                      {
                        title: "Người giao → người nhận",
                        render: (_, h) => `${personOf(h.from_user_id)} → ${personOf(h.to_user_id)}`,
                      },
                      {
                        title: "Loại / trạng thái",
                        width: 200,
                        render: (_, h) => (
                          <Space size={4} wrap>
                            <Tag color={labelOf(HANDOVER_TYPE, h.report_type).color}>{labelOf(HANDOVER_TYPE, h.report_type).text}</Tag>
                            <Tag color={labelOf(HANDOVER_STATUS, h.status).color}>{labelOf(HANDOVER_STATUS, h.status).text}</Tag>
                          </Space>
                        ),
                      },
                      { title: "Hạn trả", width: 140, render: (_, h) => (h.due_at ? formatDateTime(h.due_at) : "—") },
                      { title: "Biên bản", width: 250, render: (_, h) => <AttachmentLinks compact attachments={h.attachments ?? []} /> },
                    ]}
                  />
                ),
              },
              {
                key: "holdings",
                label: `Thiết bị đã giữ (${myHoldings.length})`,
                children: (
                  <Table<Assignment>
                    rowKey="id"
                    dataSource={myHoldings}
                    pagination={{ pageSize: 10 }}
                    locale={{ emptyText: <Empty description="Chưa có lịch sử" /> }}
                    columns={[
                      {
                        title: "Thiết bị",
                        render: (_, a) => (
                          <Space direction="vertical" size={0}>
                            <Typography.Text strong>{a.device_asset_tag}</Typography.Text>
                            <Typography.Text type="secondary">{a.device_name}</Typography.Text>
                          </Space>
                        ),
                      },
                      { title: "Nhận từ", render: (_, a) => a.assigned_by_username ?? "—" },
                      { title: "Nhận lúc", width: 150, render: (_, a) => formatDateTime(a.assigned_at) },
                      {
                        title: "Kết thúc",
                        width: 170,
                        render: (_, a) => (a.returned_at ? formatDateTime(a.returned_at) : <Tag color="green">Đang giữ</Tag>),
                      },
                      { title: "Ghi chú", render: (_, a) => a.note ?? "—" },
                    ]}
                  />
                ),
              },
            ]}
          />
        </QueryState>
      </Card>
    </>
  );
}
