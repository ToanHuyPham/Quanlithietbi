"use client";

import { Empty, Space, Tag, Timeline, Typography } from "antd";

import type { UserBrief } from "@/api/hooks";
import type { Assignment, Handover } from "@/api/types";
import { formatDateTime } from "@/lib/format";
import { HANDOVER_STATUS, HANDOVER_TYPE, labelOf } from "@/lib/labels";
import { AttachmentLinks } from "./AttachmentLinks";

type Props = {
  /** Các lần giữ máy (assignment) của MỘT thiết bị */
  assignments: Assignment[];
  /** Biên bản bàn giao của thiết bị đó (để lấy loại + file đính kèm) */
  handovers: Handover[];
  users: Map<string, UserBrief>;
};

function nameOf(users: Map<string, UserBrief>, id: string, fallback?: string | null): string {
  const user = users.get(id);
  return user ? `${user.full_name} (${user.username})` : (fallback ?? id.slice(0, 8));
}

/**
 * Lịch sử bàn giao của một thiết bị theo thời gian: ngày - người giao - người nhận - loại - biên bản.
 * Mỗi mốc là một assignment; nếu assignment sinh ra từ biên bản bàn giao thì hiện thêm loại/trạng thái/tệp.
 */
export function HandoverTimeline({ assignments, handovers, users }: Props) {
  if (assignments.length === 0) return <Empty description="Thiết bị chưa từng được cấp phát" />;

  const byNewAssignment = new Map(handovers.map((h) => [h.new_assignment_id, h]));
  const sorted = [...assignments].sort((x, y) => x.assigned_at.localeCompare(y.assigned_at));

  return (
    <Timeline
      items={sorted.map((a) => {
        const report = byNewAssignment.get(a.id);
        const giver = nameOf(users, a.assigned_by_user_id, a.assigned_by_username);
        const receiver = nameOf(users, a.assigned_to_user_id, a.assigned_to_full_name);
        const isCurrent = a.returned_at === null;
        const isRevert = !report && (a.note ?? "").startsWith("Hoàn tác");

        let kind = <Tag color="blue">Cấp phát</Tag>;
        if (report) {
          const type = labelOf(HANDOVER_TYPE, report.report_type);
          const status = labelOf(HANDOVER_STATUS, report.status);
          kind = (
            <>
              <Tag color={type.color}>{type.text}</Tag>
              <Tag color={status.color}>{status.text}</Tag>
            </>
          );
        } else if (isRevert) {
          kind = <Tag color="red">Hoàn tác về người giao</Tag>;
        }

        return {
          key: a.id,
          color: isCurrent ? "green" : "gray",
          children: (
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <Space wrap>
                <Typography.Text strong>{formatDateTime(a.assigned_at)}</Typography.Text>
                {kind}
                {isCurrent ? <Tag color="green">Đang giữ</Tag> : null}
              </Space>
              <Typography.Text>
                {giver} → <Typography.Text strong>{receiver}</Typography.Text>
              </Typography.Text>
              {report?.due_at ? <Typography.Text type="secondary">Hạn trả: {formatDateTime(report.due_at)}</Typography.Text> : null}
              {a.note ? <Typography.Text type="secondary">Ghi chú: {a.note}</Typography.Text> : null}
              {a.returned_at ? (
                <Typography.Text type="secondary">Kết thúc: {formatDateTime(a.returned_at)}</Typography.Text>
              ) : null}
              {report ? <AttachmentLinks attachments={report.attachments ?? []} /> : null}
            </Space>
          ),
        };
      })}
    />
  );
}
