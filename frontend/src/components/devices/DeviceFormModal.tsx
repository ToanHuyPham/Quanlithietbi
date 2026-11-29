"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, DatePicker, Form, Input, InputNumber, Modal, Select } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { QK, useModels } from "@/api/hooks";
import type { DeviceAdmin } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { fetchAdminDevice } from "./api";

type FormValues = {
  model_id?: string;
  name: string;
  asset_tag: string;
  serial_number: string;
  quantity: number;
  location?: string;
  warranty?: Dayjs | null;
  purchase_price?: number | null;
  supplier?: string;
};

function toFormValues(device: DeviceAdmin): FormValues {
  return {
    model_id: device.model_id,
    name: device.name,
    asset_tag: device.asset_tag,
    serial_number: device.serial_number,
    quantity: 1,
    location: device.location ?? undefined,
    warranty: device.warranty_expire_at ? dayjs(device.warranty_expire_at) : null,
    purchase_price: device.purchase_price,
    supplier: device.supplier ?? undefined,
  };
}

/**
 * Thêm mới (device = null) hoặc sửa thiết bị. Component được mount lại mỗi lần mở
 * nên Idempotency-Key và giá trị form luôn mới.
 */
export function DeviceFormModal({ device, onClose }: { device: DeviceAdmin | null; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>();
  const { message } = App.useApp();
  const models = useModels();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const queryClient = useQueryClient();
  const idempotency = useIdempotencyKey();
  // version đang sửa: gửi kèm để backend phát hiện người khác đã sửa trước (409 OPTIMISTIC_LOCK_CONFLICT)
  const [version, setVersion] = useState(device?.version ?? 1);
  const isEdit = device !== null;

  const save = useMutation({
    mutationFn: async (values: FormValues) => {
      const warranty = values.warranty ? values.warranty.endOf("day").toISOString() : null;
      if (device) {
        return unwrap(
          api.PATCH("/api/v1/devices/{device_id}", {
            params: { path: { device_id: device.id } },
            body: {
              name: values.name,
              location: values.location ?? null,
              warranty_expire_at: warranty,
              purchase_price: values.purchase_price ?? null,
              supplier: values.supplier ?? null,
              version,
            },
          }),
        );
      }
      return unwrap(
        api.POST("/api/v1/devices", {
          params: { header: { "Idempotency-Key": idempotency.key } },
          body: {
            model_id: values.model_id ?? null,
            name: values.name,
            asset_tag: values.asset_tag,
            serial_number: values.serial_number,
            quantity: values.quantity,
            location: values.location ?? null,
            warranty_expire_at: warranty,
            purchase_price: values.purchase_price ?? null,
            supplier: values.supplier ?? null,
          },
        }),
      );
    },
    onSuccess: async () => {
      message.success(isEdit ? "Đã cập nhật thiết bị" : "Đã thêm thiết bị");
      await invalidate(QK.devices, QK.dashboard, QK.logs);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: { CONFLICT: "Asset tag hoặc serial đã tồn tại." },
        onReload: async () => {
          if (!device) return;
          const fresh = await queryClient.fetchQuery({
            queryKey: QK.device(device.id),
            queryFn: () => fetchAdminDevice(device.id),
          });
          form.setFieldsValue(toFormValues(fresh));
          setVersion(fresh.version);
          message.info("Đã tải dữ liệu mới nhất, bạn có thể sửa lại.");
        },
      }),
  });

  const assetModels = (models.data ?? []).filter((m) => m.kind === "ASSET");

  return (
    <Modal
      open
      title={device ? `Sửa thiết bị ${device.asset_tag}` : "Thêm thiết bị"}
      okText={isEdit ? "Lưu" : "Thêm"}
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={save.isPending}
      width={640}
    >
      <Form<FormValues>
        form={form}
        layout="vertical"
        initialValues={device ? toFormValues(device) : { quantity: 1 }}
        onFinish={(values) => save.mutate(values)}
      >
        <Form.Item name="model_id" label="Model" rules={[{ required: !isEdit, message: "Chọn model" }]}>
          <Select
            disabled={isEdit}
            loading={models.isPending}
            placeholder="Chọn model thiết bị"
            showSearch
            optionFilterProp="label"
            options={assetModels.map((m) => ({ value: m.id, label: `${m.name} (${m.brand})` }))}
          />
        </Form.Item>
        <Form.Item name="name" label="Tên thiết bị" rules={[{ required: true, message: "Nhập tên thiết bị" }]}>
          <Input placeholder="VD: Dell Latitude 5440 #09" />
        </Form.Item>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", columnGap: 12 }}>
          <Form.Item name="asset_tag" label="Asset tag" rules={[{ required: true, message: "Nhập asset tag" }]}>
            <Input disabled={isEdit} placeholder="IT-DELL-09" />
          </Form.Item>
          <Form.Item name="serial_number" label="Serial" rules={[{ required: true, message: "Nhập serial" }]}>
            <Input disabled={isEdit} />
          </Form.Item>
          {!isEdit ? (
            <Form.Item
              name="quantity"
              label="Số lượng"
              tooltip="Tạo nhiều máy cùng lúc: asset tag/serial được thêm hậu tố -1, -2..."
            >
              <InputNumber min={1} max={50} style={{ width: "100%" }} />
            </Form.Item>
          ) : null}
          <Form.Item name="location" label="Vị trí">
            <Input placeholder="Kho tầng 1" />
          </Form.Item>
          <Form.Item name="warranty" label="Hết bảo hành">
            <DatePicker format="DD/MM/YYYY" style={{ width: "100%" }} />
          </Form.Item>
          <Form.Item name="purchase_price" label="Giá mua (₫)">
            <InputNumber min={0} step={100000} style={{ width: "100%" }} />
          </Form.Item>
          <Form.Item name="supplier" label="Nhà cung cấp">
            <Input />
          </Form.Item>
        </div>
      </Form>
    </Modal>
  );
}
