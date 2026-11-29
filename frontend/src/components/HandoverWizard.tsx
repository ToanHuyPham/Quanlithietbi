"use client";

import { InboxOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, App, Button, DatePicker, Descriptions, Flex, Form, Input, Modal, Radio, Select, Steps, Upload } from "antd";
import type { UploadFile } from "antd";
import type { Dayjs } from "dayjs";
import dayjs from "dayjs";
import { useState } from "react";

import { apiFetch } from "@/api/client";
import { QK, useDirectory } from "@/api/hooks";
import type { components } from "@/api/schema";
import type { DeviceUser } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { formatDateTime, formatFileSize } from "@/lib/format";
import { HANDOVER_TYPE, labelOf } from "@/lib/labels";
import { NOTIFICATION_KEYS } from "./NotificationBell";
import { useCurrentUser } from "./CurrentUser";

// Khớp với kiểm tra ở backend (app/core/storage.py)
const ALLOWED_EXT = [".jpg", ".jpeg", ".png", ".pdf", ".doc", ".docx"];
const MAX_BYTES = 10 * 1024 * 1024;

type ReportType = "TRANSFER" | "LOAN";

/**
 * Wizard bàn giao 3 bước: (1) người nhận + hình thức, (2) tải biên bản, (3) xác nhận.
 * File được kiểm tra loại/dung lượng NGAY ở trình duyệt trước khi gửi.
 */
export function HandoverWizard({ device, onClose }: { device: DeviceUser; onClose: () => void }) {
  const me = useCurrentUser();
  const { message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const directory = useDirectory();
  const idempotency = useIdempotencyKey(); // 1 key cho cả lần mở wizard; bấm gửi lại sau lỗi mạng vẫn dùng key này

  const [step, setStep] = useState(0);
  const [toUserId, setToUserId] = useState<string | null>(null);
  const [reportType, setReportType] = useState<ReportType>("TRANSFER");
  const [dueAt, setDueAt] = useState<Dayjs | null>(null);
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const recipients = (directory.data ?? []).filter((u) => u.id !== me.id);
  const recipient = recipients.find((u) => u.id === toUserId);

  const submit = useMutation({
    mutationFn: async () => {
      if (!toUserId || !file) throw new Error("missing data");
      const body = new FormData();
      body.append("device_id", device.id);
      body.append("to_user_id", toUserId);
      body.append("report_type", reportType);
      if (reportType === "LOAN" && dueAt) body.append("due_at", dueAt.endOf("day").toISOString());
      if (note.trim()) body.append("note", note.trim());
      body.append("file", file, file.name);
      // multipart nên gọi apiFetch (vẫn có token + refresh) thay vì client có type
      const res = await apiFetch("/api/v1/handovers", {
        method: "POST",
        body,
        headers: { "Idempotency-Key": idempotency.key },
      });
      return (await res.json()) as components["schemas"]["ApiResponse_HandoverReportOut_"];
    },
    onSuccess: async (result) => {
      message.success(
        result.data.status === "PENDING_CONFIRM"
          ? "Đã gửi biên bản bàn giao, chờ Admin xác nhận."
          : "Đã cho mượn thiết bị (được chấp nhận ngay).",
      );
      await invalidate(QK.devices, QK.assignments, QK.handovers, NOTIFICATION_KEYS.all);
      onClose();
    },
    onError: (error) =>
      handleError(error, {
        messages: {
          FORBIDDEN: "Bạn không còn là người giữ thiết bị này (có thể Admin vừa thu hồi).",
          NOT_FOUND: "Người nhận không tồn tại hoặc đã bị khóa.",
        },
        onRefetch: async () => {
          await invalidate(QK.devices, QK.assignments, QK.handovers);
          onClose();
        },
      }),
  });

  function validateFile(candidate: File): string | null {
    const ext = candidate.name.slice(candidate.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED_EXT.includes(ext)) return "Chỉ chấp nhận JPG, PNG, PDF, DOC, DOCX.";
    if (candidate.size === 0) return "Tệp rỗng.";
    if (candidate.size > MAX_BYTES) return `Tệp quá lớn (${formatFileSize(candidate.size)}), tối đa 10 MB.`;
    return null;
  }

  const step1Valid = toUserId !== null && (reportType === "TRANSFER" || dueAt !== null);
  const fileList: UploadFile[] = file ? [{ uid: "1", name: file.name, size: file.size, status: "done" }] : [];

  return (
    <Modal
      open
      width={720}
      title={`Bàn giao ${device.asset_tag} · ${device.name}`}
      onCancel={onClose}
      maskClosable={false}
      footer={
        <Flex justify="space-between">
          <Button onClick={onClose}>Hủy</Button>
          <Flex gap={8}>
            {step > 0 ? (
              <Button onClick={() => setStep(step - 1)} disabled={submit.isPending}>
                Quay lại
              </Button>
            ) : null}
            {step < 2 ? (
              <Button
                type="primary"
                disabled={(step === 0 && !step1Valid) || (step === 1 && !file)}
                onClick={() => setStep(step + 1)}
              >
                Tiếp tục
              </Button>
            ) : (
              <Button type="primary" loading={submit.isPending} onClick={() => submit.mutate()}>
                Xác nhận bàn giao
              </Button>
            )}
          </Flex>
        </Flex>
      }
    >
      <Steps
        current={step}
        style={{ margin: "8px 0 24px" }}
        items={[{ title: "Người nhận & hình thức" }, { title: "Biên bản" }, { title: "Xác nhận" }]}
      />

      {step === 0 ? (
        <Form layout="vertical">
          <Form.Item label="Người nhận" required>
            <Select
              showSearch
              value={toUserId ?? undefined}
              onChange={(value: string) => setToUserId(value)}
              loading={directory.isPending}
              placeholder="Tìm theo tên, username hoặc phòng ban"
              optionFilterProp="label"
              options={recipients.map((u) => ({
                value: u.id,
                label: `${u.full_name} (${u.username})${u.department ? ` - ${u.department}` : ""}`,
              }))}
            />
          </Form.Item>
          <Form.Item label="Hình thức" required>
            <Radio.Group value={reportType} onChange={(e) => setReportType(e.target.value as ReportType)}>
              <Radio.Button value="TRANSFER">Bàn giao (cần Admin xác nhận)</Radio.Button>
              <Radio.Button value="LOAN">Cho mượn (chấp nhận ngay)</Radio.Button>
            </Radio.Group>
          </Form.Item>
          {reportType === "LOAN" ? (
            <Form.Item label="Hạn trả" required>
              <DatePicker
                value={dueAt}
                onChange={(value) => setDueAt(value)}
                format="DD/MM/YYYY"
                disabledDate={(d) => d.isBefore(dayjs().startOf("day"))}
              />
            </Form.Item>
          ) : null}
          <Form.Item label="Ghi chú">
            <Input.TextArea rows={2} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
          </Form.Item>
        </Form>
      ) : null}

      {step === 1 ? (
        <>
          <Upload.Dragger
            accept={ALLOWED_EXT.join(",")}
            maxCount={1}
            fileList={fileList}
            onRemove={() => setFile(null)}
            beforeUpload={(candidate) => {
              const problem = validateFile(candidate);
              setFileError(problem);
              if (!problem) setFile(candidate);
              return false; // không upload ngay; gửi cùng form ở bước xác nhận
            }}
          >
            <p className="ant-upload-drag-icon">
              <InboxOutlined />
            </p>
            <p className="ant-upload-text">Kéo thả hoặc bấm để chọn đơn/biên bản bàn giao</p>
            <p className="ant-upload-hint">JPG, PNG, PDF, DOC, DOCX · tối đa 10 MB</p>
          </Upload.Dragger>
          {fileError ? <Alert type="error" showIcon message={fileError} style={{ marginTop: 12 }} /> : null}
        </>
      ) : null}

      {step === 2 ? (
        <>
          {reportType === "TRANSFER" ? (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 16 }}
              message="Thiết bị chuyển sang người nhận ngay, nhưng biên bản cần Admin xác nhận. Nếu Admin từ chối, thiết bị tự quay về bạn."
            />
          ) : null}
          <Descriptions bordered column={1} size="small">
            <Descriptions.Item label="Thiết bị">
              {device.asset_tag} · {device.name}
            </Descriptions.Item>
            <Descriptions.Item label="Người nhận">
              {recipient ? `${recipient.full_name} (${recipient.username})` : "—"}
            </Descriptions.Item>
            <Descriptions.Item label="Hình thức">{labelOf(HANDOVER_TYPE, reportType).text}</Descriptions.Item>
            {reportType === "LOAN" ? (
              <Descriptions.Item label="Hạn trả">
                {dueAt ? formatDateTime(dueAt.endOf("day").toISOString()) : "—"}
              </Descriptions.Item>
            ) : null}
            <Descriptions.Item label="Ghi chú">{note.trim() || "—"}</Descriptions.Item>
            <Descriptions.Item label="Biên bản">
              {file ? `${file.name} (${formatFileSize(file.size)})` : "—"}
            </Descriptions.Item>
          </Descriptions>
        </>
      ) : null}
    </Modal>
  );
}
