"use client";

import { DeleteOutlined, DownOutlined, EditOutlined, SwapOutlined, UserAddOutlined, UserDeleteOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { App, Button, Dropdown, Space, type MenuProps } from "antd";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { QK } from "@/api/hooks";
import type { DeviceAdmin } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { useInvalidate } from "@/hooks/useInvalidate";
import { DEVICE_STATUS, DEVICE_STATUS_TRANSITIONS, labelOf } from "@/lib/labels";
import { AssignModal } from "./AssignModal";
import { DeviceFormModal } from "./DeviceFormModal";
import { ReturnModal } from "./ReturnModal";

type Dialog = "edit" | "assign" | "return" | null;

/**
 * Các thao tác Admin trên một thiết bị: sửa, cấp phát, thu hồi, đổi trạng thái (chỉ hiện
 * chuyển đổi hợp lệ theo state machine), xóa mềm. Dùng ở bảng danh sách và trang chi tiết.
 */
export function DeviceActions({ device, onDeleted }: { device: DeviceAdmin; onDeleted?: () => void }) {
  const { modal, message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const [dialog, setDialog] = useState<Dialog>(null);

  const changeStatus = useMutation({
    mutationFn: (status: "IN_STOCK" | "REPAIRING" | "LOST" | "RETIRED") =>
      unwrap(
        api.PATCH("/api/v1/devices/{device_id}/status", {
          params: { path: { device_id: device.id } },
          body: { status, version: device.version },
        }),
      ),
    onSuccess: async (updated) => {
      message.success(`${updated.asset_tag}: ${labelOf(DEVICE_STATUS, updated.status).text}`);
      await invalidate(QK.devices, QK.assignments, QK.handovers, QK.dashboard, QK.logs);
    },
    onError: (error) => handleError(error, { onReload: () => invalidate(QK.devices) }),
  });

  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/devices/{device_id}", { params: { path: { device_id: device.id } } })),
    onSuccess: async () => {
      message.success(`Đã xóa ${device.asset_tag}`);
      await invalidate(QK.devices, QK.dashboard, QK.logs);
      onDeleted?.();
    },
    onError: (error) => handleError(error, { messages: { CONFLICT: "Không thể xóa thiết bị đang được cấp phát. Hãy thu hồi trước." } }),
  });

  function confirmStatus(next: "IN_STOCK" | "REPAIRING" | "LOST" | "RETIRED") {
    const from = labelOf(DEVICE_STATUS, device.status).text;
    const to = labelOf(DEVICE_STATUS, next).text;
    modal.confirm({
      title: `Đổi trạng thái ${device.asset_tag}?`,
      content:
        device.status === "ASSIGNED"
          ? `${from} → ${to}. Thiết bị sẽ được thu hồi khỏi người đang giữ.`
          : `${from} → ${to}.`,
      okText: "Đổi trạng thái",
      cancelText: "Hủy",
      okButtonProps: { danger: next === "LOST" || next === "RETIRED" },
      onOk: () => changeStatus.mutateAsync(next).catch(() => undefined),
    });
  }

  function confirmDelete() {
    modal.confirm({
      title: `Xóa thiết bị ${device.asset_tag}?`,
      content: "Thiết bị sẽ bị ẩn khỏi danh sách (xóa mềm). Lịch sử vẫn được giữ lại.",
      okText: "Xóa",
      okButtonProps: { danger: true },
      cancelText: "Hủy",
      onOk: () => remove.mutateAsync().catch(() => undefined),
    });
  }

  const transitions = (DEVICE_STATUS_TRANSITIONS[device.status] ?? []).filter(
    (s): s is "IN_STOCK" | "REPAIRING" | "LOST" | "RETIRED" =>
      s === "IN_STOCK" || s === "REPAIRING" || s === "LOST" || s === "RETIRED",
  );

  const items: MenuProps["items"] = [
    {
      key: "assign",
      icon: <UserAddOutlined />,
      label: "Cấp phát",
      disabled: device.status !== "IN_STOCK",
      onClick: () => setDialog("assign"),
    },
    {
      key: "return",
      icon: <UserDeleteOutlined />,
      label: "Thu hồi",
      disabled: device.status !== "ASSIGNED",
      onClick: () => setDialog("return"),
    },
    {
      key: "status",
      icon: <SwapOutlined />,
      label: "Đổi trạng thái",
      disabled: transitions.length === 0,
      children: transitions.map((s) => ({
        key: `status-${s}`,
        label: labelOf(DEVICE_STATUS, s).text,
        onClick: () => confirmStatus(s),
      })),
    },
    { type: "divider" },
    {
      key: "delete",
      icon: <DeleteOutlined />,
      label: "Xóa",
      danger: true,
      disabled: device.status === "ASSIGNED",
      onClick: confirmDelete,
    },
  ];

  return (
    <>
      <Space size={4}>
        <Button size="small" icon={<EditOutlined />} onClick={() => setDialog("edit")}>
          Sửa
        </Button>
        <Dropdown menu={{ items }} trigger={["click"]}>
          <Button size="small" loading={changeStatus.isPending || remove.isPending}>
            Thao tác <DownOutlined />
          </Button>
        </Dropdown>
      </Space>
      {dialog === "edit" ? <DeviceFormModal device={device} onClose={() => setDialog(null)} /> : null}
      {dialog === "assign" ? <AssignModal device={device} onClose={() => setDialog(null)} /> : null}
      {dialog === "return" ? <ReturnModal device={device} onClose={() => setDialog(null)} /> : null}
    </>
  );
}
