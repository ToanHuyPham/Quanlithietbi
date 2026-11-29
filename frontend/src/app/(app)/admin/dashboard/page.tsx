"use client";

import {
  AlertOutlined,
  ClockCircleOutlined,
  FileProtectOutlined,
  InboxOutlined,
  LaptopOutlined,
  SafetyCertificateOutlined,
  ShoppingCartOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Card, Col, List, Row, Statistic, Tag, Typography } from "antd";
import Link from "next/link";
import type { ReactNode } from "react";

import { api, unwrap } from "@/api/client";
import { QK } from "@/api/hooks";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { DEVICE_STATUS, labelOf } from "@/lib/labels";

/** Thẻ thống kê bấm được: mở danh sách đã lọc tương ứng. */
function StatCard({
  title,
  value,
  href,
  icon,
  color,
  hint,
}: {
  title: string;
  value: number;
  href: string;
  icon: ReactNode;
  color: string;
  hint?: string;
}) {
  return (
    <Link href={href}>
      <Card hoverable>
        <Statistic title={title} value={value} prefix={icon} valueStyle={{ color: value > 0 ? color : undefined }} />
        {hint ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {hint}
          </Typography.Text>
        ) : null}
      </Card>
    </Link>
  );
}

export default function AdminDashboardPage() {
  const summary = useQuery({ queryKey: QK.dashboard, queryFn: () => unwrap(api.GET("/api/v1/dashboard/summary")) });
  const s = summary.data;

  return (
    <>
      <PageHeader
        title="Tổng quan"
        subtitle="Bấm vào từng thẻ để mở danh sách tương ứng"
        extra={<RefreshButton onClick={() => summary.refetch()} loading={summary.isFetching} />}
      />
      <QueryState isPending={summary.isPending} isError={summary.isError} error={summary.error} onRetry={() => summary.refetch()}>
        {s ? (
          <>
            <Typography.Title level={5}>Việc cần xử lý</Typography.Title>
            <Row gutter={[16, 16]}>
              <Col span={6}>
                <StatCard
                  title="Yêu cầu chờ duyệt"
                  value={s.pending_requests}
                  href="/admin/requests"
                  icon={<ShoppingCartOutlined />}
                  color="#d48806"
                />
              </Col>
              <Col span={6}>
                <StatCard
                  title="Đã duyệt, chờ cấp"
                  value={s.approved_requests}
                  href="/admin/requests?status=APPROVED"
                  icon={<InboxOutlined />}
                  color="#1677ff"
                />
              </Col>
              <Col span={6}>
                <StatCard
                  title="Biên bản chờ xác nhận"
                  value={s.pending_handovers}
                  href="/admin/handovers"
                  icon={<FileProtectOutlined />}
                  color="#d48806"
                />
              </Col>
              <Col span={6}>
                <StatCard
                  title="Mượn quá hạn"
                  value={s.overdue_loans}
                  href="/admin/handovers?tab=overdue"
                  icon={<ClockCircleOutlined />}
                  color="#cf1322"
                />
              </Col>
            </Row>

            <Typography.Title level={5} style={{ marginTop: 24 }}>
              Thiết bị ({s.total_devices})
            </Typography.Title>
            <Row gutter={[16, 16]}>
              {Object.keys(DEVICE_STATUS).map((status) => (
                <Col key={status} flex="1 1 0">
                  <StatCard
                    title={labelOf(DEVICE_STATUS, status).text}
                    value={s.devices_by_status[status] ?? 0}
                    href={`/admin/devices?status=${status}`}
                    icon={<LaptopOutlined />}
                    color="#1f1f1f"
                  />
                </Col>
              ))}
              <Col flex="1 1 0">
                <StatCard
                  title="Hết bảo hành ≤ 30 ngày"
                  value={s.expiring_warranties_30d}
                  href="/admin/devices?sort=warranty"
                  icon={<SafetyCertificateOutlined />}
                  color="#d4380d"
                  hint="Mở danh sách sắp xếp theo hạn bảo hành"
                />
              </Col>
            </Row>

            <Typography.Title level={5} style={{ marginTop: 24 }}>
              Vật tư dưới ngưỡng
            </Typography.Title>
            <Card>
              <List
                dataSource={s.low_stock_items}
                locale={{ emptyText: "Mọi vật tư đều đủ hàng" }}
                renderItem={(item) => (
                  <List.Item
                    extra={
                      <Link href="/admin/inventory">
                        <Tag color="red">Nhập kho</Tag>
                      </Link>
                    }
                  >
                    <List.Item.Meta
                      avatar={<AlertOutlined style={{ color: "#cf1322", fontSize: 18 }} />}
                      title={item.model_name}
                      description={`Còn ${item.quantity} / ngưỡng tối thiểu ${item.min_threshold}`}
                    />
                  </List.Item>
                )}
              />
            </Card>
          </>
        ) : null}
      </QueryState>
    </>
  );
}
