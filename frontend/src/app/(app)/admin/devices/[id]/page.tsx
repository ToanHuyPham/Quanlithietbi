"use client";

import { ArrowLeftOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Card, Collapse, Descriptions, Empty, List, Space, Tabs, Tag, Typography } from "antd";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

import { api, unwrapCursor, unwrapPage } from "@/api/client";
import { QK, useAllHandovers, useModelMap, useUserMap } from "@/api/hooks";
import { AttachmentLinks } from "@/components/AttachmentLinks";
import { AuditDiff } from "@/components/AuditDiff";
import { fetchAdminDevice } from "@/components/devices/api";
import { DeviceActions } from "@/components/devices/DeviceActions";
import { WarrantyTag } from "@/components/devices/WarrantyTag";
import { HandoverTimeline } from "@/components/HandoverTimeline";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { formatDateTime, formatMoney } from "@/lib/format";
import { DEVICE_STATUS, HANDOVER_TYPE, labelOf } from "@/lib/labels";

export default function AdminDeviceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const models = useModelMap();
  const users = useUserMap(true);

  const device = useQuery({ queryKey: QK.device(id), queryFn: () => fetchAdminDevice(id) });
  const assignments = useQuery({
    queryKey: [...QK.assignments, "device", id],
    queryFn: () =>
      unwrapPage(
        api.GET("/api/v1/assignments", {
          params: { query: { device_id: id, page_size: 100, sort_order: "asc" } },
        }),
      ),
  });
  // Backend chưa lọc biên bản theo thiết bị -> tải tất cả rồi lọc (docs/backend-gaps.md mục 2)
  const allHandovers = useAllHandovers();
  const handovers = (allHandovers.data ?? []).filter((h) => h.device_id === id);
  const audit = useQuery({
    queryKey: [...QK.logs, "audit", "device", id],
    queryFn: () =>
      unwrapCursor(
        api.GET("/api/v1/logs/audit", { params: { query: { entity_type: "device", entity_id: id, limit: 100 } } }),
      ),
  });

  function refreshAll() {
    void device.refetch();
    void assignments.refetch();
    void allHandovers.refetch();
    void audit.refetch();
  }

  const d = device.data;

  return (
    <>
      <PageHeader
        title={d ? `${d.asset_tag} · ${d.name}` : "Chi tiết thiết bị"}
        extra={
          <>
            <Link href="/admin/devices">
              <Button icon={<ArrowLeftOutlined />}>Danh sách</Button>
            </Link>
            <RefreshButton onClick={refreshAll} loading={device.isFetching} />
          </>
        }
      />
      <QueryState isPending={device.isPending} isError={device.isError} error={device.error} onRetry={() => device.refetch()}>
        {d ? (
          <Card>
            <Tabs
              items={[
                {
                  key: "info",
                  label: "Thông tin",
                  children: (
                    <>
                      <Space style={{ marginBottom: 16 }}>
                        <DeviceActions device={d} onDeleted={() => router.push("/admin/devices")} />
                      </Space>
                      <Descriptions bordered column={2} size="middle">
                        <Descriptions.Item label="Asset tag">{d.asset_tag}</Descriptions.Item>
                        <Descriptions.Item label="Serial">{d.serial_number}</Descriptions.Item>
                        <Descriptions.Item label="Tên">{d.name}</Descriptions.Item>
                        <Descriptions.Item label="Model">{models.get(d.model_id)?.name ?? "—"}</Descriptions.Item>
                        <Descriptions.Item label="Trạng thái">
                          <Tag color={labelOf(DEVICE_STATUS, d.status).color}>{labelOf(DEVICE_STATUS, d.status).text}</Tag>
                        </Descriptions.Item>
                        <Descriptions.Item label="Người giữ">
                          {d.current_holder_full_name ? `${d.current_holder_full_name} (${d.current_holder_username ?? ""})` : "—"}
                        </Descriptions.Item>
                        <Descriptions.Item label="Vị trí">{d.location ?? "—"}</Descriptions.Item>
                        <Descriptions.Item label="Bảo hành">
                          <WarrantyTag value={d.warranty_expire_at} />
                        </Descriptions.Item>
                        <Descriptions.Item label="Giá mua">{formatMoney(d.purchase_price)}</Descriptions.Item>
                        <Descriptions.Item label="Nhà cung cấp">{d.supplier ?? "—"}</Descriptions.Item>
                        <Descriptions.Item label="Ngày tạo">{formatDateTime(d.created_at)}</Descriptions.Item>
                        <Descriptions.Item label="Cập nhật">
                          {formatDateTime(d.updated_at)} (version {d.version})
                        </Descriptions.Item>
                      </Descriptions>
                    </>
                  ),
                },
                {
                  key: "history",
                  label: "Lịch sử bàn giao",
                  children: (
                    <QueryState
                      isPending={assignments.isPending || allHandovers.isPending}
                      isError={assignments.isError || allHandovers.isError}
                      error={assignments.error ?? allHandovers.error}
                      onRetry={() => {
                        void assignments.refetch();
                        void allHandovers.refetch();
                      }}
                    >
                      <HandoverTimeline assignments={assignments.data?.items ?? []} handovers={handovers} users={users} />
                    </QueryState>
                  ),
                },
                {
                  key: "files",
                  label: `Tệp đính kèm (${handovers.reduce((n, h) => n + (h.attachments?.length ?? 0), 0)})`,
                  children: (
                    <QueryState
                      isPending={allHandovers.isPending}
                      isError={allHandovers.isError}
                      error={allHandovers.error}
                      onRetry={() => allHandovers.refetch()}
                      isEmpty={handovers.length === 0}
                      emptyText="Chưa có biên bản bàn giao nào"
                    >
                      <List
                        dataSource={handovers}
                        renderItem={(h) => (
                          <List.Item>
                            <List.Item.Meta
                              title={
                                <Space>
                                  <Tag color={labelOf(HANDOVER_TYPE, h.report_type).color}>
                                    {labelOf(HANDOVER_TYPE, h.report_type).text}
                                  </Tag>
                                  <span>
                                    {users.get(h.from_user_id)?.full_name ?? "?"} → {users.get(h.to_user_id)?.full_name ?? "?"}
                                  </span>
                                  <Typography.Text type="secondary">{formatDateTime(h.created_at)}</Typography.Text>
                                </Space>
                              }
                              description={<AttachmentLinks attachments={h.attachments ?? []} />}
                            />
                          </List.Item>
                        )}
                      />
                    </QueryState>
                  ),
                },
                {
                  key: "audit",
                  label: "Nhật ký thay đổi",
                  children: (
                    <QueryState
                      isPending={audit.isPending}
                      isError={audit.isError}
                      error={audit.error}
                      onRetry={() => audit.refetch()}
                      isEmpty={(audit.data?.items.length ?? 0) === 0}
                      emptyText="Chưa có thay đổi nào"
                    >
                      {(audit.data?.items.length ?? 0) > 0 ? (
                        <Collapse
                          items={(audit.data?.items ?? []).map((log) => ({
                            key: log.id,
                            label: (
                              <Space>
                                <Typography.Text strong>{log.action}</Typography.Text>
                                <span>bởi {log.actor_id ? (users.get(log.actor_id)?.full_name ?? "?") : "Hệ thống"}</span>
                                <Typography.Text type="secondary">{formatDateTime(log.created_at)}</Typography.Text>
                              </Space>
                            ),
                            children: <AuditDiff before={log.before_json} after={log.after_json} />,
                          }))}
                        />
                      ) : (
                        <Empty />
                      )}
                    </QueryState>
                  ),
                },
              ]}
            />
          </Card>
        ) : null}
      </QueryState>
    </>
  );
}
