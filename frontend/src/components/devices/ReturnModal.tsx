"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, App, Form, Input, Modal, Radio, Skeleton } from "antd";

import { api, unwrap } from "@/api/client";
import { QK } from "@/api/hooks";
import type { DeviceAdmin } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { useInvalidate } from "@/hooks/useInvalidate";
import { fetchActiveAssignment } from "./api";

type FormValues = { target_status: "IN_STOCK" | "REPAIRING"; note?: string };

/** Admin thu hồi thiết bị đang được giữ (về kho hoặc đi sửa chữa). */
export function ReturnModal({ device, onClose }: { device: DeviceAdmin; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>();
  const { message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();

  const active = useQuery({
    queryKey: [...QK.assignments, "active", device.id],
    queryFn: () => fetchActiveAssignment(device.id),
  });

  const giveBack = useMutation({
    mutationFn: (values: FormValues) => {
      if (!active.data) throw new Error("No active assignment");
      return unwrap(
        api.POST("/api/v1/assignments/{assignment_id}/return", {
          params: { path: { assignment_id: active.data.id } },
          body: { target_status: values.target_status, note: values.note ?? null },
        }),
      );
    },
    onSuccess: async () => {
      message.success(`Đã thu hồi ${device.asset_tag}`);
      await invalidate(QK.devices, QK.assignments, QK.handovers, QK.dashboard, QK.users, QK.logs);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: { CONFLICT: "Thiết bị đã được thu hồi trước đó." },
        onRefetch: async () => {
          await invalidate(QK.devices, QK.assignments);
          onClose();
        },
      }),
  });

  return (
    <Modal
      open
      title={`Thu hồi ${device.asset_tag}`}
      okText="Thu hồi"
      okButtonProps={{ danger: true, disabled: !active.data }}
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={giveBack.isPending}
    >
      {active.isPending ? (
        <Skeleton active />
      ) : !active.data ? (
        <Alert type="warning" showIcon message="Thiết bị không còn ai giữ (có thể vừa được thu hồi)." />
      ) : (
        <>
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message={`Đang giữ: ${active.data.assigned_to_full_name ?? active.data.assigned_to_username ?? ""}`}
            description="Nếu thiết bị đang có biên bản bàn giao chờ xác nhận, biên bản đó sẽ bị đánh dấu DISPUTED."
          />
          <Form<FormValues>
            form={form}
            layout="vertical"
            initialValues={{ target_status: "IN_STOCK" }}
            onFinish={(values) => giveBack.mutate(values)}
          >
            <Form.Item name="target_status" label="Sau khi thu hồi">
              <Radio.Group
                options={[
                  { value: "IN_STOCK", label: "Nhập lại kho" },
                  { value: "REPAIRING", label: "Gửi sửa chữa" },
                ]}
              />
            </Form.Item>
            <Form.Item name="note" label="Lý do / ghi chú">
              <Input.TextArea rows={2} maxLength={500} />
            </Form.Item>
          </Form>
        </>
      )}
    </Modal>
  );
}
