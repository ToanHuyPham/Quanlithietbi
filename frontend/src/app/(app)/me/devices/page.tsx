"use client";

import { SwapOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Card, Col, Descriptions, Row, Tag } from "antd";
import { useState } from "react";

import { api, unwrapPage } from "@/api/client";
import { QK, useModelMap } from "@/api/hooks";
import type { DeviceUser } from "@/api/types";
import { WarrantyTag } from "@/components/devices/WarrantyTag";
import { HandoverWizard } from "@/components/HandoverWizard";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { DEVICE_STATUS, labelOf } from "@/lib/labels";

/** Thiết bị nhân viên đang giữ (backend chỉ trả về máy của chính mình) + nút "Bàn giao". */
export default function MyDevicesPage() {
  const models = useModelMap();
  const [handingOver, setHandingOver] = useState<DeviceUser | null>(null);

  const devices = useQuery({
    queryKey: [...QK.devices, "mine"],
    queryFn: () => unwrapPage(api.GET("/api/v1/devices", { params: { query: { page_size: 100 } } })),
  });
  const items = devices.data?.items ?? [];

  return (
    <>
      <PageHeader
        title="Thiết bị của tôi"
        subtitle="Các thiết bị bạn đang giữ"
        extra={<RefreshButton onClick={() => devices.refetch()} loading={devices.isFetching} />}
      />
      <QueryState
        isPending={devices.isPending}
        isError={devices.isError}
        error={devices.error}
        onRetry={() => devices.refetch()}
        isEmpty={items.length === 0}
        emptyText="Bạn chưa giữ thiết bị nào"
      >
        <Row gutter={[16, 16]}>
          {items.map((d) => {
            const status = labelOf(DEVICE_STATUS, d.status);
            return (
              <Col key={d.id} xs={24} md={12} xl={8}>
                <Card
                  title={d.name}
                  extra={<Tag color={status.color}>{status.text}</Tag>}
                  actions={[
                    <Button key="handover" type="link" icon={<SwapOutlined />} onClick={() => setHandingOver(d)}>
                      Bàn giao
                    </Button>,
                  ]}
                >
                  <Descriptions column={1} size="small">
                    <Descriptions.Item label="Asset tag">{d.asset_tag}</Descriptions.Item>
                    <Descriptions.Item label="Model">{models.get(d.model_id)?.name ?? "—"}</Descriptions.Item>
                    <Descriptions.Item label="Vị trí">{d.location ?? "—"}</Descriptions.Item>
                    <Descriptions.Item label="Bảo hành">
                      <WarrantyTag value={d.warranty_expire_at} />
                    </Descriptions.Item>
                  </Descriptions>
                </Card>
              </Col>
            );
          })}
        </Row>
      </QueryState>
      {handingOver ? <HandoverWizard device={handingOver} onClose={() => setHandingOver(null)} /> : null}
    </>
  );
}
