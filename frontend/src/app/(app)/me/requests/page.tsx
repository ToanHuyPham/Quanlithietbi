"use client";

import { MinusCircleOutlined, PlusOutlined, StopOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { App, Button, Card, Empty, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography } from "antd";
import { useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK, useModelMap, useModels } from "@/api/hooks";
import type { DeviceModel, RequestItem } from "@/api/types";
import { NOTIFICATION_KEYS } from "@/components/NotificationBell";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { RequestItemsProgress } from "@/components/requests/RequestItemsProgress";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { formatDateTime } from "@/lib/format";
import { labelOf, REQUEST_STATUS } from "@/lib/labels";

type CreateForm = { reason: string; items: { model_id: string; quantity_requested: number }[] };

/** Nhãn tồn kho cho người dùng: vật tư biết số lượng; tài sản backend chưa cho User xem (gap mục 6). */
function stockHint(model: DeviceModel): { text: string; color: string } {
  if (model.kind !== "CONSUMABLE") return { text: "Không rõ tồn kho", color: "default" };
  const qty = model.stock_quantity ?? 0;
  return qty > 0 ? { text: `Còn hàng (${qty})`, color: "green" } : { text: "Hết hàng", color: "red" };
}

function CreateRequestModal({ onClose }: { onClose: () => void }) {
  const [form] = Form.useForm<CreateForm>();
  const { message } = App.useApp();
  const models = useModels();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const idempotency = useIdempotencyKey(); // 1 key cho lần mở form này

  const create = useMutation({
    mutationFn: (values: CreateForm) =>
      unwrap(
        api.POST("/api/v1/requests", {
          params: { header: { "Idempotency-Key": idempotency.key } },
          body: { reason: values.reason.trim(), items: values.items },
        }),
      ),
    onSuccess: async () => {
      message.success("Đã gửi yêu cầu, chờ Admin duyệt");
      await invalidate(QK.requests, NOTIFICATION_KEYS.all);
      onClose();
    },
    onError: (error) => handleError(error, { form }),
  });

  return (
    <Modal
      open
      width={640}
      title="Tạo yêu cầu cấp phát"
      okText="Gửi yêu cầu"
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={create.isPending}
    >
      <Form<CreateForm>
        form={form}
        layout="vertical"
        initialValues={{ items: [{ quantity_requested: 1 }] }}
        onFinish={(values) => create.mutate(values)}
      >
        <Form.Item
          name="reason"
          label="Lý do"
          rules={[
            { required: true, message: "Nhập lý do" },
            { min: 3, message: "Tối thiểu 3 ký tự" },
          ]}
        >
          <Input.TextArea rows={2} maxLength={1000} placeholder="VD: Chuột cũ bị hỏng" />
        </Form.Item>
        <Form.List name="items">
          {(fields, { add, remove }) => (
            <>
              {fields.map((field) => (
                <Space key={field.key} align="baseline" style={{ display: "flex" }}>
                  <Form.Item
                    name={[field.name, "model_id"]}
                    rules={[{ required: true, message: "Chọn thiết bị/vật tư" }]}
                    style={{ width: 400 }}
                  >
                    <Select
                      showSearch
                      placeholder="Chọn thiết bị / vật tư"
                      loading={models.isPending}
                      optionFilterProp="title"
                      options={(models.data ?? []).map((m) => {
                        const hint = stockHint(m);
                        return {
                          value: m.id,
                          title: m.name,
                          label: (
                            <Space>
                              <span>{m.name}</span>
                              <Tag color={hint.color}>{hint.text}</Tag>
                            </Space>
                          ),
                        };
                      })}
                    />
                  </Form.Item>
                  <Form.Item name={[field.name, "quantity_requested"]} rules={[{ required: true, message: "SL" }]}>
                    <InputNumber min={1} max={100} style={{ width: 90 }} />
                  </Form.Item>
                  {fields.length > 1 ? <MinusCircleOutlined onClick={() => remove(field.name)} /> : null}
                </Space>
              ))}
              <Button type="dashed" block icon={<PlusOutlined />} onClick={() => add({ quantity_requested: 1 })}>
                Thêm dòng
              </Button>
            </>
          )}
        </Form.List>
        <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          Hết hàng vẫn gửi được: Admin sẽ cấp khi có hàng (yêu cầu nằm trong Backlog).
        </Typography.Paragraph>
      </Form>
    </Modal>
  );
}

export default function MyRequestsPage() {
  const { modal, message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const modelMap = useModelMap();
  const [creating, setCreating] = useState(false);
  const [page, setPage] = useState(1);

  const requests = useQuery({
    queryKey: [...QK.requests, "mine", page],
    queryFn: () => unwrapPage(api.GET("/api/v1/requests", { params: { query: { page, page_size: 10 } } })),
  });

  const cancel = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST("/api/v1/requests/{request_id}/cancel", { params: { path: { request_id: id } } })),
    onSuccess: async () => {
      message.success("Đã hủy yêu cầu");
      await invalidate(QK.requests);
    },
    onError: (error) =>
      handleError(error, { messages: { INVALID_STATE_TRANSITION: "Yêu cầu vừa được Admin xử lý nên không hủy được nữa." } }),
  });

  function confirmCancel(r: RequestItem) {
    modal.confirm({
      title: "Hủy yêu cầu này?",
      content: r.reason,
      okText: "Hủy yêu cầu",
      okButtonProps: { danger: true },
      cancelText: "Không",
      onOk: () => cancel.mutateAsync(r.id).catch(() => undefined),
    });
  }

  return (
    <>
      <PageHeader
        title="Yêu cầu của tôi"
        extra={
          <>
            <RefreshButton onClick={() => requests.refetch()} loading={requests.isFetching} />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
              Tạo yêu cầu
            </Button>
          </>
        }
      />
      <Card>
        <QueryState isPending={requests.isPending} isError={requests.isError} error={requests.error} onRetry={() => requests.refetch()}>
          <Table<RequestItem>
            rowKey="id"
            dataSource={requests.data?.items ?? []}
            locale={{ emptyText: <Empty description="Bạn chưa gửi yêu cầu nào" /> }}
            pagination={{ current: page, pageSize: 10, total: requests.data?.meta.total ?? 0, onChange: setPage }}
            columns={[
              { title: "Gửi lúc", dataIndex: "created_at", width: 140, render: (v: string) => formatDateTime(v) },
              {
                title: "Lý do",
                render: (_, r) => (
                  <Space direction="vertical" size={0}>
                    <span>{r.reason}</span>
                    {r.reject_reason ? (
                      <Typography.Text type="danger" style={{ fontSize: 12 }}>
                        Lý do từ chối: {r.reject_reason}
                      </Typography.Text>
                    ) : null}
                  </Space>
                ),
              },
              {
                title: "Tiến độ",
                width: 320,
                render: (_, r) => <RequestItemsProgress items={r.items ?? []} models={modelMap} />,
              },
              {
                title: "Trạng thái",
                dataIndex: "status",
                width: 140,
                render: (v: string) => <Tag color={labelOf(REQUEST_STATUS, v).color}>{labelOf(REQUEST_STATUS, v).text}</Tag>,
              },
              {
                title: "",
                width: 110,
                render: (_, r) =>
                  r.status === "PENDING" ? (
                    <Button size="small" danger icon={<StopOutlined />} onClick={() => confirmCancel(r)}>
                      Hủy
                    </Button>
                  ) : null,
              },
            ]}
          />
        </QueryState>
      </Card>
      {creating ? <CreateRequestModal onClose={() => setCreating(false)} /> : null}
    </>
  );
}
