"use client";

import { CheckOutlined, CloseOutlined, GiftOutlined, StopOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQueries, useQuery } from "@tanstack/react-query";
import { App, Button, Card, Empty, Form, Input, Modal, Select, Skeleton, Space, Table, Tabs, Tag, Typography } from "antd";
import { Suspense, useMemo, useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK, useModelMap, useModels, useUserMap } from "@/api/hooks";
import type { BacklogItem, RequestItem } from "@/api/types";
import { NOTIFICATION_KEYS } from "@/components/NotificationBell";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { RequestItemsProgress } from "@/components/requests/RequestItemsProgress";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { useUrlQuery } from "@/hooks/useUrlQuery";
import { formatDateTime } from "@/lib/format";
import { labelOf, REQUEST_STATUS } from "@/lib/labels";

const RACE_MESSAGES = {
  INVALID_STATE_TRANSITION: "Yêu cầu vừa được Admin khác xử lý. Danh sách đã được làm mới.",
  OUT_OF_STOCK: "Kho vừa hết hàng (có thể yêu cầu khác được cấp trước). Danh sách đã được làm mới.",
};

/** Hộp thoại cấp phát: Idempotency-Key sinh 1 lần khi mở, bấm lại sau lỗi mạng không cấp trùng. */
function FulfillModal({
  request,
  available,
  onClose,
}: {
  request: RequestItem;
  available: Map<string, number>;
  onClose: () => void;
}) {
  const { message } = App.useApp();
  const models = useModelMap();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const idempotency = useIdempotencyKey();
  const [note, setNote] = useState("");

  const fulfill = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/requests/{request_id}/fulfill", {
          params: { path: { request_id: request.id }, header: { "Idempotency-Key": idempotency.key } },
          body: { note: note.trim() || null },
        }),
      ),
    onSuccess: async (result) => {
      message.success(
        result.status === "FULFILLED" ? "Đã cấp đủ yêu cầu" : "Đã cấp một phần, phần còn lại nằm trong Backlog",
      );
      await invalidate(QK.requests, QK.models, QK.devices, QK.stock, QK.dashboard, QK.logs, NOTIFICATION_KEYS.all);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        messages: RACE_MESSAGES,
        onRefetch: async () => {
          await invalidate(QK.requests, QK.models, QK.devices);
          onClose();
        },
      }),
  });

  return (
    <Modal
      open
      title="Cấp phát theo yêu cầu"
      okText="Cấp phát"
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => fulfill.mutate()}
      confirmLoading={fulfill.isPending}
    >
      <Typography.Paragraph type="secondary">
        Hệ thống cấp tối đa số lượng kho đang có; thiếu thì yêu cầu chuyển sang &quot;Cấp một phần&quot;.
      </Typography.Paragraph>
      <RequestItemsProgress items={request.items ?? []} models={models} available={available} />
      <Form layout="vertical" style={{ marginTop: 16 }}>
        <Form.Item label="Ghi chú">
          <Input.TextArea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function RequestsPageInner() {
  const url = useUrlQuery();
  const tab = url.get("tab") === "backlog" ? "backlog" : "queue";
  const status = url.get("status") || "PENDING"; // "ALL" = mọi trạng thái
  const page = Number(url.get("page")) || 1;
  const { modal, message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const models = useModels();
  const modelMap = useModelMap();
  const users = useUserMap(true);
  const [fulfilling, setFulfilling] = useState<RequestItem | null>(null);
  const [rejecting, setRejecting] = useState<RequestItem | null>(null);
  const [rejectForm] = Form.useForm<{ reject_reason: string }>();

  const query = { status: status === "ALL" ? null : status, page, page_size: 10 };
  const requests = useQuery({
    queryKey: [...QK.requests, "admin", query],
    // Backend tự sắp FIFO (cũ nhất trước) cho PENDING / APPROVED / PARTIALLY_FULFILLED
    queryFn: () => unwrapPage(api.GET("/api/v1/requests", { params: { query } })),
    placeholderData: keepPreviousData,
  });
  const backlog = useQuery({
    queryKey: [...QK.requests, "backlog"],
    queryFn: () => unwrap(api.GET("/api/v1/requests/backlog", { params: { query: { limit: 100 } } })),
    enabled: tab === "backlog",
  });

  // "Kho còn X": vật tư lấy tồn kho từ model; tài sản đếm số máy IN_STOCK theo model
  const assetModelIds = useMemo(() => {
    const ids = new Set<string>();
    for (const r of requests.data?.items ?? []) {
      for (const item of r.items ?? []) if (modelMap.get(item.model_id)?.kind === "ASSET") ids.add(item.model_id);
    }
    return Array.from(ids);
  }, [requests.data, modelMap]);
  const assetCounts = useQueries({
    queries: assetModelIds.map((id) => ({
      queryKey: [...QK.devices, "in-stock-count", id],
      queryFn: async () => {
        const res = await unwrapPage(
          api.GET("/api/v1/devices", { params: { query: { model_id: id, status: "IN_STOCK", page_size: 1 } } }),
        );
        return [id, res.meta.total] as const;
      },
    })),
  });
  const available = new Map<string, number>();
  for (const m of models.data ?? []) if (m.kind === "CONSUMABLE") available.set(m.id, m.stock_quantity ?? 0);
  for (const q of assetCounts) if (q.data) available.set(q.data[0], q.data[1]);

  const act = useMutation({
    mutationFn: async (vars: { action: "approve" | "close" | "reject"; id: string; reason?: string }) => {
      const path = { request_id: vars.id };
      if (vars.action === "approve") return unwrap(api.POST("/api/v1/requests/{request_id}/approve", { params: { path } }));
      if (vars.action === "close") return unwrap(api.POST("/api/v1/requests/{request_id}/close", { params: { path } }));
      return unwrap(
        api.POST("/api/v1/requests/{request_id}/reject", { params: { path }, body: { reject_reason: vars.reason ?? "" } }),
      );
    },
    onSuccess: async (result) => {
      message.success(`Yêu cầu: ${labelOf(REQUEST_STATUS, result.status).text}`);
      setRejecting(null);
      await invalidate(QK.requests, QK.dashboard, QK.logs, NOTIFICATION_KEYS.all);
    },
    onError: (error) =>
      handleError(error, {
        form: rejecting ? rejectForm : undefined,
        messages: RACE_MESSAGES,
        onRefetch: async () => {
          setRejecting(null);
          await invalidate(QK.requests);
        },
      }),
  });

  function confirmApprove(r: RequestItem) {
    modal.confirm({
      title: "Duyệt yêu cầu này?",
      content: `Người yêu cầu: ${users.get(r.requester_id)?.full_name ?? "?"}`,
      okText: "Duyệt",
      cancelText: "Hủy",
      onOk: () => act.mutateAsync({ action: "approve", id: r.id }).catch(() => undefined),
    });
  }

  function confirmClose(r: RequestItem) {
    modal.confirm({
      title: "Đóng yêu cầu?",
      content: "Phần chưa cấp sẽ bị hủy (CLOSED). Phần đã cấp vẫn được giữ nguyên.",
      okText: "Đóng yêu cầu",
      okButtonProps: { danger: true },
      cancelText: "Hủy",
      onOk: () => act.mutateAsync({ action: "close", id: r.id }).catch(() => undefined),
    });
  }

  return (
    <>
      <PageHeader
        title="Yêu cầu cấp phát"
        subtitle="Hàng đợi xử lý theo thứ tự gửi (FIFO)"
        extra={
          <RefreshButton
            loading={requests.isFetching}
            onClick={() => {
              void requests.refetch();
              void backlog.refetch();
              void models.refetch();
            }}
          />
        }
      />
      <Card>
        <Tabs
          activeKey={tab}
          onChange={(key) => url.set({ tab: key === "queue" ? null : key })}
          items={[
            { key: "queue", label: "Hàng đợi" },
            { key: "backlog", label: "Backlog (chờ hàng)" },
          ]}
        />
        {tab === "queue" ? (
          <>
            <Select
              style={{ width: 220, marginBottom: 12 }}
              value={status}
              onChange={(value: string) => url.set({ status: value === "PENDING" ? null : value, page: null })}
              options={[
                { value: "ALL", label: "Tất cả trạng thái" },
                ...Object.entries(REQUEST_STATUS).map(([value, l]) => ({ value, label: l.text })),
              ]}
            />
            <QueryState
              isPending={requests.isPending}
              isError={requests.isError}
              error={requests.error}
              onRetry={() => requests.refetch()}
            >
              <Table<RequestItem>
                rowKey="id"
                dataSource={requests.data?.items ?? []}
                loading={requests.isFetching && !requests.isPending}
                locale={{ emptyText: <Empty description="Không có yêu cầu nào" /> }}
                pagination={{
                  current: page,
                  pageSize: 10,
                  total: requests.data?.meta.total ?? 0,
                  showTotal: (total) => `${total} yêu cầu`,
                  onChange: (next) => url.set({ page: next === 1 ? null : next }),
                }}
                columns={[
                  { title: "Gửi lúc", dataIndex: "created_at", width: 135, render: (v: string) => formatDateTime(v) },
                  {
                    title: "Người yêu cầu",
                    width: 170,
                    render: (_, r) => users.get(r.requester_id)?.full_name ?? "?",
                  },
                  {
                    title: "Lý do",
                    render: (_, r) => (
                      <Space direction="vertical" size={0}>
                        <span>{r.reason}</span>
                        {r.reject_reason ? (
                          <Typography.Text type="danger" style={{ fontSize: 12 }}>
                            Từ chối: {r.reject_reason}
                          </Typography.Text>
                        ) : null}
                      </Space>
                    ),
                  },
                  {
                    title: "Tiến độ (đã cấp / yêu cầu · kho còn)",
                    width: 300,
                    render: (_, r) => <RequestItemsProgress items={r.items ?? []} models={modelMap} available={available} />,
                  },
                  {
                    title: "Trạng thái",
                    dataIndex: "status",
                    width: 130,
                    render: (v: string) => <Tag color={labelOf(REQUEST_STATUS, v).color}>{labelOf(REQUEST_STATUS, v).text}</Tag>,
                  },
                  {
                    title: "",
                    width: 200,
                    render: (_, r) => (
                      <Space wrap size={4}>
                        {r.status === "PENDING" ? (
                          <>
                            <Button size="small" type="primary" icon={<CheckOutlined />} onClick={() => confirmApprove(r)}>
                              Duyệt
                            </Button>
                            <Button
                              size="small"
                              danger
                              icon={<CloseOutlined />}
                              onClick={() => {
                                rejectForm.resetFields();
                                setRejecting(r);
                              }}
                            >
                              Từ chối
                            </Button>
                          </>
                        ) : null}
                        {r.status === "APPROVED" || r.status === "PARTIALLY_FULFILLED" ? (
                          <>
                            <Button size="small" type="primary" icon={<GiftOutlined />} onClick={() => setFulfilling(r)}>
                              Cấp phát
                            </Button>
                            <Button size="small" danger icon={<StopOutlined />} onClick={() => confirmClose(r)}>
                              Đóng
                            </Button>
                          </>
                        ) : null}
                      </Space>
                    ),
                  },
                ]}
              />
            </QueryState>
          </>
        ) : (
          <QueryState
            isPending={backlog.isPending}
            isError={backlog.isError}
            error={backlog.error}
            onRetry={() => backlog.refetch()}
          >
            <Table<BacklogItem>
              rowKey="item_id"
              dataSource={backlog.data ?? []}
              pagination={false}
              locale={{ emptyText: <Empty description="Không có yêu cầu nào đang chờ hàng" /> }}
              columns={[
                { title: "Gửi lúc", dataIndex: "request_created_at", width: 150, render: (v: string) => formatDateTime(v) },
                { title: "Người yêu cầu", render: (_, b) => users.get(b.requester_id)?.full_name ?? "?" },
                { title: "Model", dataIndex: "model_name" },
                {
                  title: "Đã cấp / yêu cầu",
                  width: 160,
                  render: (_, b) => `${b.quantity_fulfilled}/${b.quantity_requested}`,
                },
                {
                  title: "Còn thiếu",
                  dataIndex: "quantity_remaining",
                  width: 110,
                  render: (v: number) => <Typography.Text type="danger">{v}</Typography.Text>,
                },
                {
                  title: "Kho còn",
                  width: 110,
                  render: (_, b) => available.get(b.model_id) ?? "—",
                },
                {
                  title: "Trạng thái",
                  dataIndex: "request_status",
                  width: 140,
                  render: (v: string) => <Tag color={labelOf(REQUEST_STATUS, v).color}>{labelOf(REQUEST_STATUS, v).text}</Tag>,
                },
              ]}
            />
          </QueryState>
        )}
      </Card>

      {fulfilling ? <FulfillModal request={fulfilling} available={available} onClose={() => setFulfilling(null)} /> : null}

      <Modal
        open={rejecting !== null}
        title="Từ chối yêu cầu?"
        okText="Từ chối"
        okButtonProps={{ danger: true }}
        cancelText="Hủy"
        confirmLoading={act.isPending}
        onCancel={() => setRejecting(null)}
        onOk={() => rejectForm.submit()}
      >
        <Form
          form={rejectForm}
          layout="vertical"
          onFinish={(values) => {
            if (rejecting) act.mutate({ action: "reject", id: rejecting.id, reason: values.reject_reason });
          }}
        >
          <Form.Item
            name="reject_reason"
            label="Lý do từ chối (người yêu cầu sẽ thấy)"
            rules={[
              { required: true, message: "Nhập lý do" },
              { min: 3, message: "Tối thiểu 3 ký tự" },
            ]}
          >
            <Input.TextArea rows={3} maxLength={500} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

export default function AdminRequestsPage() {
  return (
    <Suspense fallback={<Skeleton active />}>
      <RequestsPageInner />
    </Suspense>
  );
}
