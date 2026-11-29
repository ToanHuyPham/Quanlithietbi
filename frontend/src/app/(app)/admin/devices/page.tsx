"use client";

import { PlusOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button, Card, Checkbox, Empty, Input, Select, Skeleton, Space, Table, Tag, Typography } from "antd";
import Link from "next/link";
import { Suspense, useState } from "react";

import { api, unwrapPage } from "@/api/client";
import { QK, useModelMap } from "@/api/hooks";
import { isAdminDevice, type DeviceAdmin } from "@/api/types";
import { DeviceActions } from "@/components/devices/DeviceActions";
import { DeviceFormModal } from "@/components/devices/DeviceFormModal";
import { WarrantyTag } from "@/components/devices/WarrantyTag";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { useUrlQuery } from "@/hooks/useUrlQuery";
import { DEVICE_STATUS, labelOf } from "@/lib/labels";

const SORTS: Record<string, { sort_by: string; sort_order: "asc" | "desc"; label: string }> = {
  newest: { sort_by: "created_at", sort_order: "desc", label: "Mới thêm" },
  warranty: { sort_by: "warranty_expire_at", sort_order: "asc", label: "Sắp hết bảo hành" },
  tag: { sort_by: "asset_tag", sort_order: "asc", label: "Asset tag A-Z" },
};

function DevicesPageInner() {
  const url = useUrlQuery();
  const search = url.get("q");
  const status = url.get("status");
  const unassignedOnly = url.get("unassigned") === "1";
  const sortKey = SORTS[url.get("sort")] ? url.get("sort") : "newest";
  const page = Number(url.get("page")) || 1;
  const pageSize = Number(url.get("size")) || 10;
  const sort = SORTS[sortKey];

  const [creating, setCreating] = useState(false);
  const models = useModelMap();

  const query = {
    search: search || null,
    status: status || null,
    unassigned_only: unassignedOnly,
    page,
    page_size: pageSize,
    sort_by: sort.sort_by,
    sort_order: sort.sort_order,
  };
  const devices = useQuery({
    queryKey: [...QK.devices, "list", query],
    queryFn: () => unwrapPage(api.GET("/api/v1/devices", { params: { query } })),
    placeholderData: keepPreviousData, // giữ bảng cũ trong lúc đổi trang, tránh nháy
  });

  const rows: DeviceAdmin[] = (devices.data?.items ?? []).filter(isAdminDevice);

  return (
    <>
      <PageHeader
        title="Thiết bị"
        subtitle="Quản lý tài sản (ASSET): cấp phát, thu hồi, đổi trạng thái"
        extra={
          <>
            <RefreshButton onClick={() => devices.refetch()} loading={devices.isFetching} />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
              Thêm thiết bị
            </Button>
          </>
        }
      />
      <Card>
        <Space wrap style={{ marginBottom: 16 }}>
          <Input.Search
            key={search /* đặt lại ô tìm kiếm khi URL đổi */}
            allowClear
            defaultValue={search}
            placeholder="Tìm tên, asset tag, serial..."
            style={{ width: 300 }}
            onSearch={(value) => url.set({ q: value.trim(), page: null })}
          />
          <Select
            allowClear
            placeholder="Trạng thái"
            style={{ width: 180 }}
            value={status || undefined}
            onChange={(value: string | undefined) => url.set({ status: value ?? null, page: null })}
            options={Object.entries(DEVICE_STATUS).map(([value, l]) => ({ value, label: l.text }))}
          />
          <Checkbox
            checked={unassignedOnly}
            onChange={(e) => url.set({ unassigned: e.target.checked ? "1" : null, page: null })}
          >
            Chỉ máy chưa cấp
          </Checkbox>
          <Select
            style={{ width: 190 }}
            value={sortKey}
            onChange={(value: string) => url.set({ sort: value === "newest" ? null : value, page: null })}
            options={Object.entries(SORTS).map(([value, s]) => ({ value, label: `Sắp xếp: ${s.label}` }))}
          />
        </Space>

        <QueryState
          isPending={devices.isPending}
          isError={devices.isError}
          error={devices.error}
          onRetry={() => devices.refetch()}
        >
          <Table<DeviceAdmin>
            rowKey="id"
            dataSource={rows}
            loading={devices.isFetching && !devices.isPending}
            locale={{ emptyText: <Empty description="Không có thiết bị phù hợp bộ lọc" /> }}
            pagination={{
              current: page,
              pageSize,
              total: devices.data?.meta.total ?? 0,
              showSizeChanger: true,
              pageSizeOptions: [10, 20, 50],
              showTotal: (total) => `${total} thiết bị`,
              onChange: (nextPage, nextSize) =>
                url.set({ page: nextPage === 1 ? null : nextPage, size: nextSize === 10 ? null : nextSize }),
            }}
            columns={[
              {
                title: "Asset tag",
                dataIndex: "asset_tag",
                width: 130,
                render: (_, d) => <Link href={`/admin/devices/${d.id}`}>{d.asset_tag}</Link>,
              },
              {
                title: "Thiết bị",
                render: (_, d) => (
                  <Space direction="vertical" size={0}>
                    <Typography.Text strong>{d.name}</Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {models.get(d.model_id)?.name ?? ""} · Serial: {d.serial_number}
                    </Typography.Text>
                  </Space>
                ),
              },
              {
                title: "Trạng thái",
                dataIndex: "status",
                width: 130,
                render: (value: string) => {
                  const l = labelOf(DEVICE_STATUS, value);
                  return <Tag color={l.color}>{l.text}</Tag>;
                },
              },
              {
                title: "Người giữ / Vị trí",
                width: 190,
                render: (_, d) => (
                  <Space direction="vertical" size={0}>
                    <span>{d.current_holder_full_name ?? "—"}</span>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {d.location ?? ""}
                    </Typography.Text>
                  </Space>
                ),
              },
              {
                title: "Bảo hành",
                dataIndex: "warranty_expire_at",
                width: 200,
                render: (value: string | null) => <WarrantyTag value={value} />,
              },
              { title: "", width: 170, render: (_, d) => <DeviceActions device={d} /> },
            ]}
          />
        </QueryState>
      </Card>
      {creating ? <DeviceFormModal device={null} onClose={() => setCreating(false)} /> : null}
    </>
  );
}

export default function AdminDevicesPage() {
  // useSearchParams (trong useUrlQuery) cần nằm trong Suspense khi build
  return (
    <Suspense fallback={<Skeleton active />}>
      <DevicesPageInner />
    </Suspense>
  );
}
