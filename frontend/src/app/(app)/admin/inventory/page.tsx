"use client";

import { BookOutlined, ExportOutlined, ImportOutlined, WarningOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Alert, App, Button, Card, Drawer, Empty, Form, Input, InputNumber, Modal, Space, Table, Tag, Typography } from "antd";
import { useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK, useModels, useUserMap } from "@/api/hooks";
import type { DeviceModel, StockMovement } from "@/api/types";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { formatDateTime } from "@/lib/format";
import { labelOf, MOVEMENT_TYPE } from "@/lib/labels";

type AdjustMode = "import" | "export";

function AdjustModal({ model, mode, onClose }: { model: DeviceModel; mode: AdjustMode; onClose: () => void }) {
  const [form] = Form.useForm<{ amount: number; reason?: string }>();
  const { message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const idempotency = useIdempotencyKey();

  const adjust = useMutation({
    mutationFn: (values: { amount: number; reason?: string }) =>
      unwrap(
        api.POST("/api/v1/device-models/{model_id}/stock/adjust", {
          params: { path: { model_id: model.id }, header: { "Idempotency-Key": idempotency.key } },
          body: {
            delta: mode === "import" ? values.amount : -values.amount,
            version: model.stock_version ?? 1, // backend từ chối (409) nếu tồn kho vừa bị người khác đổi
            reason: values.reason?.trim() || null,
          },
        }),
      ),
    onSuccess: async (stock) => {
      message.success(`${model.name}: tồn kho còn ${stock.quantity}`);
      await invalidate(QK.models, QK.stock, QK.dashboard, QK.logs);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: { OUT_OF_STOCK: "Không đủ hàng để xuất." },
        onReload: async () => {
          await invalidate(QK.models);
          onClose();
        },
      }),
  });

  return (
    <Modal
      open
      title={`${mode === "import" ? "Nhập kho" : "Xuất kho"}: ${model.name}`}
      okText={mode === "import" ? "Nhập kho" : "Xuất kho"}
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={adjust.isPending}
    >
      <Typography.Paragraph>
        Tồn kho hiện tại: <b>{model.stock_quantity ?? 0}</b>
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ amount: 1 }} onFinish={(values) => adjust.mutate(values)}>
        <Form.Item name="amount" label="Số lượng" rules={[{ required: true, message: "Nhập số lượng" }]}>
          <InputNumber
            min={1}
            max={mode === "export" ? Math.max(1, model.stock_quantity ?? 1) : 10000}
            style={{ width: "100%" }}
          />
        </Form.Item>
        <Form.Item name="reason" label={mode === "import" ? "Ghi chú (VD: số PO)" : "Lý do xuất"}>
          <Input maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function LedgerDrawer({ model, onClose }: { model: DeviceModel; onClose: () => void }) {
  const users = useUserMap(true);
  const [page, setPage] = useState(1);
  const ledger = useQuery({
    queryKey: [...QK.stock, "movements", model.id, page],
    queryFn: () =>
      unwrapPage(
        api.GET("/api/v1/device-models/{model_id}/stock/movements", {
          params: { path: { model_id: model.id }, query: { page, page_size: 15 } },
        }),
      ),
    placeholderData: keepPreviousData,
  });

  return (
    <Drawer open width={880} title={`Sổ cái kho: ${model.name}`} onClose={onClose}>
      <QueryState isPending={ledger.isPending} isError={ledger.isError} error={ledger.error} onRetry={() => ledger.refetch()}>
        <Table<StockMovement>
          rowKey="id"
          size="small"
          dataSource={ledger.data?.items ?? []}
          locale={{ emptyText: <Empty description="Chưa có biến động kho" /> }}
          pagination={{
            current: page,
            pageSize: 15,
            total: ledger.data?.meta.total ?? 0,
            onChange: setPage,
          }}
          columns={[
            { title: "Thời gian", dataIndex: "created_at", width: 140, render: (v: string) => formatDateTime(v) },
            {
              title: "Loại",
              dataIndex: "movement_type",
              width: 110,
              render: (v: string) => <Tag color={labelOf(MOVEMENT_TYPE, v).color}>{labelOf(MOVEMENT_TYPE, v).text}</Tag>,
            },
            {
              title: "Thay đổi",
              dataIndex: "quantity_delta",
              width: 90,
              render: (v: number) => (
                <Typography.Text type={v > 0 ? "success" : "danger"}>{v > 0 ? `+${v}` : v}</Typography.Text>
              ),
            },
            { title: "Tồn sau", dataIndex: "quantity_after", width: 80 },
            { title: "Người thực hiện", width: 150, render: (_, m) => users.get(m.actor_id)?.full_name ?? "?" },
            { title: "Ghi chú", render: (_, m) => m.note ?? "—" },
          ]}
        />
      </QueryState>
    </Drawer>
  );
}

/** Kho vật tư tiêu hao (CONSUMABLE): tồn kho, cảnh báo dưới ngưỡng, nhập/xuất, sổ cái. */
export default function InventoryPage() {
  const models = useModels();
  // Ngưỡng tối thiểu chỉ có trong dashboard cho vật tư ĐÃ dưới ngưỡng (docs/backend-gaps.md mục 4)
  const summary = useQuery({
    queryKey: QK.dashboard,
    queryFn: () => unwrap(api.GET("/api/v1/dashboard/summary")),
  });
  const [adjusting, setAdjusting] = useState<{ model: DeviceModel; mode: AdjustMode } | null>(null);
  const [ledgerOf, setLedgerOf] = useState<DeviceModel | null>(null);

  const consumables = (models.data ?? []).filter((m) => m.kind === "CONSUMABLE");
  const thresholds = new Map((summary.data?.low_stock_items ?? []).map((i) => [i.model_id, i.min_threshold]));
  const lowCount = consumables.filter((m) => thresholds.has(m.id)).length;

  return (
    <>
      <PageHeader
        title="Kho vật tư"
        subtitle="Vật tư tiêu hao (CONSUMABLE) được cấp theo số lượng"
        extra={
          <RefreshButton
            loading={models.isFetching}
            onClick={() => {
              void models.refetch();
              void summary.refetch();
            }}
          />
        }
      />
      {lowCount > 0 ? (
        <Alert
          type="warning"
          showIcon
          icon={<WarningOutlined />}
          style={{ marginBottom: 16 }}
          message={`${lowCount} vật tư đang dưới ngưỡng tối thiểu, cần nhập thêm.`}
        />
      ) : null}
      <Card>
        <QueryState isPending={models.isPending} isError={models.isError} error={models.error} onRetry={() => models.refetch()}>
          <Table<DeviceModel>
            rowKey="id"
            dataSource={consumables}
            pagination={false}
            locale={{ emptyText: <Empty description="Chưa có vật tư tiêu hao" /> }}
            columns={[
              {
                title: "Vật tư",
                render: (_, m) => (
                  <Space direction="vertical" size={0}>
                    <Typography.Text strong>{m.name}</Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {m.brand} · {m.model_code}
                    </Typography.Text>
                  </Space>
                ),
              },
              {
                title: "Tồn kho",
                width: 120,
                render: (_, m) => (
                  <Typography.Text strong style={{ fontSize: 18 }} type={thresholds.has(m.id) ? "danger" : undefined}>
                    {m.stock_quantity ?? 0}
                  </Typography.Text>
                ),
              },
              { title: "Ngưỡng tối thiểu", width: 150, render: (_, m) => thresholds.get(m.id) ?? "—" },
              {
                title: "Tình trạng",
                width: 150,
                render: (_, m) =>
                  thresholds.has(m.id) ? <Tag color="red">Dưới ngưỡng</Tag> : <Tag color="green">Đủ hàng</Tag>,
              },
              {
                title: "",
                width: 320,
                render: (_, m) => (
                  <Space>
                    <Button size="small" type="primary" icon={<ImportOutlined />} onClick={() => setAdjusting({ model: m, mode: "import" })}>
                      Nhập kho
                    </Button>
                    <Button
                      size="small"
                      icon={<ExportOutlined />}
                      disabled={(m.stock_quantity ?? 0) === 0}
                      onClick={() => setAdjusting({ model: m, mode: "export" })}
                    >
                      Xuất kho
                    </Button>
                    <Button size="small" icon={<BookOutlined />} onClick={() => setLedgerOf(m)}>
                      Sổ cái
                    </Button>
                  </Space>
                ),
              },
            ]}
          />
        </QueryState>
      </Card>
      {adjusting ? <AdjustModal model={adjusting.model} mode={adjusting.mode} onClose={() => setAdjusting(null)} /> : null}
      {ledgerOf ? <LedgerDrawer model={ledgerOf} onClose={() => setLedgerOf(null)} /> : null}
    </>
  );
}
