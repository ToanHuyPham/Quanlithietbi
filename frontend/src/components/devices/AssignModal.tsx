"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { App, Form, Input, Modal, Select, Typography } from "antd";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK } from "@/api/hooks";
import type { DeviceAdmin } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";

type FormValues = { assigned_to_user_id: string; note?: string };

/** Admin cấp phát một thiết bị IN_STOCK cho nhân viên. */
export function AssignModal({ device, onClose }: { device: DeviceAdmin; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>();
  const { message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const idempotency = useIdempotencyKey(); // sinh 1 lần khi mở dialog, dùng lại nếu bấm gửi lại

  const users = useQuery({
    queryKey: [...QK.users, "active"],
    queryFn: () => unwrapPage(api.GET("/api/v1/users", { params: { query: { is_active: true, page_size: 100 } } })),
  });

  const assign = useMutation({
    mutationFn: (values: FormValues) =>
      unwrap(
        api.POST("/api/v1/assignments", {
          params: { header: { "Idempotency-Key": idempotency.key } },
          body: { device_id: device.id, assigned_to_user_id: values.assigned_to_user_id, note: values.note ?? null },
        }),
      ),
    onSuccess: async (result) => {
      message.success(`Đã cấp ${device.asset_tag} cho ${result.assigned_to_full_name ?? "nhân viên"}`);
      await invalidate(QK.devices, QK.assignments, QK.dashboard, QK.users, QK.logs);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: {
          DEVICE_ALREADY_ASSIGNED: `${device.asset_tag} vừa được Admin khác cấp cho người khác. Danh sách đã được làm mới.`,
        },
        onRefetch: async () => {
          await invalidate(QK.devices, QK.assignments);
          onClose();
        },
      }),
  });

  return (
    <Modal
      open
      title={`Cấp phát ${device.asset_tag}`}
      okText="Cấp phát"
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={assign.isPending}
    >
      <Typography.Paragraph type="secondary">{device.name}</Typography.Paragraph>
      <Form<FormValues> form={form} layout="vertical" onFinish={(values) => assign.mutate(values)}>
        <Form.Item name="assigned_to_user_id" label="Người nhận" rules={[{ required: true, message: "Chọn người nhận" }]}>
          <Select
            showSearch
            loading={users.isPending}
            placeholder="Tìm theo tên hoặc username"
            optionFilterProp="label"
            options={(users.data?.items ?? []).map((u) => ({
              value: u.id,
              label: `${u.full_name} (${u.username})${u.department ? ` - ${u.department}` : ""}`,
            }))}
          />
        </Form.Item>
        <Form.Item name="note" label="Ghi chú">
          <Input.TextArea rows={2} maxLength={500} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
