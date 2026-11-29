"use client";

import { CheckOutlined, CloseOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { App, Button, Card, Empty, Input, Modal, Select, Skeleton, Space, Table, Tabs, Tag, Typography } from "antd";
import { Suspense, useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK, useAllHandovers, useUserMap } from "@/api/hooks";
import { isAdminDevice, type Handover } from "@/api/types";
import { AttachmentLinks } from "@/components/AttachmentLinks";
import { NOTIFICATION_KEYS } from "@/components/NotificationBell";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { useApiError } from "@/hooks/useApiError";
import { useInvalidate } from "@/hooks/useInvalidate";
import { useNow } from "@/hooks/useNow";
import { useUrlQuery } from "@/hooks/useUrlQuery";
import { describeError } from "@/lib/errors";
import { formatDateTime } from "@/lib/format";
import { HANDOVER_STATUS, HANDOVER_TYPE, labelOf } from "@/lib/labels";

type TabKey = "pending" | "overdue" | "all";

function HandoversPageInner() {
  const url = useUrlQuery();
  const tab: TabKey = url.get("tab") === "overdue" || url.get("tab") === "all" ? (url.get("tab") as TabKey) : "pending";
  const focus = url.get("focus"); // mở từ thông báo: tô sáng biên bản này
  const statusFilter = url.get("status");
  const now = useNow();
  const { modal, message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const users = useUserMap(true);
  const [rejecting, setRejecting] = useState<Handover | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  const handovers = useAllHandovers();
  const devices = useQuery({
    queryKey: [...QK.devices, "all-admin"],
    queryFn: () => unwrapPage(api.GET("/api/v1/devices", { params: { query: { page_size: 100 } } })),
  });
  const active = useQuery({
    queryKey: [...QK.assignments, "active-all"],
    queryFn: () => unwrapPage(api.GET("/api/v1/assignments", { params: { query: { active_only: true, page_size: 100 } } })),
    enabled: tab === "overdue",
  });
  const deviceMap = new Map((devices.data?.items ?? []).filter(isAdminDevice).map((d) => [d.id, d]));
  const activeIds = new Set((active.data?.items ?? []).map((a) => a.id));

  const all = handovers.data ?? [];
  const pending = all
    .filter((h) => h.status === "PENDING_CONFIRM")
    .sort((a, b) => a.created_at.localeCompare(b.created_at)); // FIFO: cũ nhất lên đầu
  // Mượn quá hạn = LOAN có hạn trả đã qua và người mượn vẫn đang giữ máy (assignment còn mở)
  const overdue = all.filter(
    (h) => h.report_type === "LOAN" && h.due_at && Date.parse(h.due_at) < now && activeIds.has(h.new_assignment_id),
  );
  const filtered = statusFilter ? all.filter((h) => h.status === statusFilter) : all;
  const rows = tab === "pending" ? pending : tab === "overdue" ? overdue : filtered;

  const confirm = useMutation({
    mutationFn: (vars: { id: string; status: "CONFIRMED" | "DISPUTED"; note?: string }) =>
      unwrap(
        api.POST("/api/v1/handovers/{handover_id}/confirm", {
          params: { path: { handover_id: vars.id } },
          body: { status: vars.status, note: vars.note ?? null },
        }),
      ),
    onSuccess: async (result) => {
      message.success(
        result.status === "CONFIRMED" ? "Đã xác nhận biên bản" : "Đã từ chối biên bản, thiết bị trả về người giao",
      );
      setRejecting(null);
      await invalidate(QK.handovers, QK.devices, QK.assignments, QK.dashboard, QK.logs, NOTIFICATION_KEYS.all);
    },
    onError: async (error) => {
      const { code } = describeError(error);
      // Tranh chấp giữa 2 Admin / trạng thái đã đổi: hiện hộp thoại rõ ràng rồi tải lại
      if (code === "HANDOVER_ALREADY_PROCESSED" || code === "CONFLICT") {
        setRejecting(null);
        modal.warning({
          title: code === "HANDOVER_ALREADY_PROCESSED" ? "Biên bản đã được xử lý" : "Không thể hoàn tác tự động",
          content:
            code === "HANDOVER_ALREADY_PROCESSED"
              ? "Một Admin khác vừa xác nhận/từ chối biên bản này trước bạn. Danh sách đã được tải lại."
              : "Người nhận đã chuyển tiếp hoặc trả thiết bị nên không thể tự trả về người giao. Hãy xử lý bằng thu hồi/cấp phát thủ công.",
        });
        await invalidate(QK.handovers, QK.devices, QK.assignments);
        return;
      }
      handleError(error);
    },
  });

  function askConfirm(h: Handover) {
    modal.confirm({
      title: "Xác nhận biên bản bàn giao?",
      content: `${users.get(h.from_user_id)?.full_name ?? "?"} → ${users.get(h.to_user_id)?.full_name ?? "?"}`,
      okText: "Xác nhận",
      cancelText: "Hủy",
      onOk: () => confirm.mutateAsync({ id: h.id, status: "CONFIRMED" }).catch(() => undefined),
    });
  }

  const loading = handovers.isPending || devices.isPending || (tab === "overdue" && active.isPending);

  return (
    <>
      <PageHeader
        title="Biên bản bàn giao"
        subtitle="Xác nhận hoặc từ chối biên bản; theo dõi thiết bị cho mượn quá hạn"
        extra={
          <RefreshButton
            loading={handovers.isFetching}
            onClick={() => {
              void handovers.refetch();
              void devices.refetch();
              void active.refetch();
            }}
          />
        }
      />
      <Card>
        <Tabs
          activeKey={tab}
          onChange={(key) => url.set({ tab: key === "pending" ? null : key, focus: null })}
          items={[
            { key: "pending", label: `Chờ xác nhận (${pending.length})` },
            { key: "overdue", label: `Mượn quá hạn${tab === "overdue" ? ` (${overdue.length})` : ""}` },
            { key: "all", label: "Tất cả" },
          ]}
        />
        {tab === "all" ? (
          <Select
            allowClear
            placeholder="Lọc trạng thái"
            style={{ width: 200, marginBottom: 12 }}
            value={statusFilter || undefined}
            onChange={(value: string | undefined) => url.set({ status: value ?? null })}
            options={Object.entries(HANDOVER_STATUS).map(([value, l]) => ({ value, label: l.text }))}
          />
        ) : null}
        <QueryState
          isPending={loading}
          isError={handovers.isError || devices.isError}
          error={handovers.error ?? devices.error}
          onRetry={() => {
            void handovers.refetch();
            void devices.refetch();
          }}
        >
          <Table<Handover>
            rowKey="id"
            dataSource={rows}
            pagination={{ pageSize: 10, showTotal: (total) => `${total} biên bản` }}
            onRow={(h) => ({ style: h.id === focus ? { background: "#e6f4ff" } : undefined })}
            locale={{
              emptyText: (
                <Empty
                  description={
                    tab === "pending" ? "Không có biên bản nào chờ xác nhận" : tab === "overdue" ? "Không có thiết bị mượn quá hạn" : "Chưa có biên bản"
                  }
                />
              ),
            }}
            columns={[
              { title: "Tạo lúc", dataIndex: "created_at", width: 135, render: (v: string) => formatDateTime(v) },
              {
                title: "Thiết bị",
                width: 170,
                render: (_, h) => {
                  const d = deviceMap.get(h.device_id);
                  return d ? (
                    <Space direction="vertical" size={0}>
                      <Typography.Text strong>{d.asset_tag}</Typography.Text>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {d.name}
                      </Typography.Text>
                    </Space>
                  ) : (
                    h.device_id.slice(0, 8)
                  );
                },
              },
              {
                title: "Người giao → người nhận",
                render: (_, h) => (
                  <span>
                    {users.get(h.from_user_id)?.full_name ?? "?"} → <b>{users.get(h.to_user_id)?.full_name ?? "?"}</b>
                  </span>
                ),
              },
              {
                title: "Loại / trạng thái / hạn trả",
                width: 200,
                render: (_, h) => (
                  <Space direction="vertical" size={2}>
                    <Space size={4}>
                      <Tag color={labelOf(HANDOVER_TYPE, h.report_type).color}>{labelOf(HANDOVER_TYPE, h.report_type).text}</Tag>
                      <Tag color={labelOf(HANDOVER_STATUS, h.status).color}>{labelOf(HANDOVER_STATUS, h.status).text}</Tag>
                    </Space>
                    {h.due_at ? (
                      <Typography.Text type={Date.parse(h.due_at) < now ? "danger" : "secondary"} style={{ fontSize: 12 }}>
                        Hạn trả: {formatDateTime(h.due_at)}
                      </Typography.Text>
                    ) : null}
                  </Space>
                ),
              },
              { title: "Biên bản", width: 250, render: (_, h) => <AttachmentLinks compact attachments={h.attachments ?? []} /> },
              {
                title: "",
                width: 185,
                render: (_, h) =>
                  h.status === "PENDING_CONFIRM" ? (
                    <Space>
                      <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => askConfirm(h)}>
                        Xác nhận
                      </Button>
                      <Button
                        size="small"
                        danger
                        icon={<CloseOutlined />}
                        onClick={() => {
                          setRejectNote("");
                          setRejecting(h);
                        }}
                      >
                        Từ chối
                      </Button>
                    </Space>
                  ) : (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {h.note ?? ""}
                    </Typography.Text>
                  ),
              },
            ]}
          />
        </QueryState>
      </Card>

      <Modal
        open={rejecting !== null}
        title="Từ chối biên bản bàn giao?"
        okText="Từ chối"
        okButtonProps={{ danger: true }}
        cancelText="Hủy"
        confirmLoading={confirm.isPending}
        onCancel={() => setRejecting(null)}
        onOk={() => {
          if (rejecting) confirm.mutate({ id: rejecting.id, status: "DISPUTED", note: rejectNote.trim() || undefined });
        }}
      >
        <Typography.Paragraph>
          Thiết bị sẽ được trả về <b>{rejecting ? (users.get(rejecting.from_user_id)?.full_name ?? "người giao") : ""}</b>.
        </Typography.Paragraph>
        <Input.TextArea
          rows={3}
          maxLength={500}
          placeholder="Lý do từ chối (VD: biên bản thiếu chữ ký)"
          value={rejectNote}
          onChange={(e) => setRejectNote(e.target.value)}
        />
      </Modal>
    </>
  );
}

export default function AdminHandoversPage() {
  return (
    <Suspense fallback={<Skeleton active />}>
      <HandoversPageInner />
    </Suspense>
  );
}
