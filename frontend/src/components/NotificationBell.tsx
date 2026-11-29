"use client";

import { BellOutlined, CheckOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Button, Drawer, Empty, List, Skeleton, Typography } from "antd";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import type { NotificationItem } from "@/api/types";
import { useApiError } from "@/hooks/useApiError";
import { formatDateTime } from "@/lib/format";
import { useCurrentUser } from "./CurrentUser";

export const NOTIFICATION_KEYS = {
  all: ["notifications"] as const,
  unread: ["notifications", "unread"] as const,
  list: ["notifications", "list"] as const,
};

/** Trang cần mở khi bấm vào một thông báo (dựa trên entity_type / entity_id). */
function linkFor(item: NotificationItem, isAdmin: boolean): string | null {
  switch (item.entity_type) {
    case "device":
      return isAdmin && item.entity_id ? `/admin/devices/${item.entity_id}` : "/me/devices";
    case "handover_report":
      return isAdmin ? `/admin/handovers${item.entity_id ? `?focus=${item.entity_id}` : ""}` : "/me/history";
    case "request":
      return isAdmin ? "/admin/requests" : "/me/requests";
    case "stock_item":
      return isAdmin ? "/admin/inventory" : null;
    default:
      return null;
  }
}

export function NotificationBell() {
  const me = useCurrentUser();
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const handleError = useApiError();

  const unread = useQuery({
    queryKey: NOTIFICATION_KEYS.unread,
    queryFn: () => unwrap(api.GET("/api/v1/notifications/unread-count")),
  });

  const list = useQuery({
    queryKey: NOTIFICATION_KEYS.list,
    queryFn: () => unwrapPage(api.GET("/api/v1/notifications", { params: { query: { page: 1, page_size: 30 } } })),
    enabled: open,
  });

  // Không polling: làm mới badge mỗi khi chuyển trang (ngoài ra còn tự làm mới khi focus lại tab).
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: NOTIFICATION_KEYS.unread });
  }, [pathname, queryClient]);

  const markRead = useMutation({
    mutationFn: (id: string) =>
      unwrap(api.POST("/api/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: NOTIFICATION_KEYS.all }),
  });

  const markAll = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/notifications/read-all")),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: NOTIFICATION_KEYS.all }),
    onError: (error) => handleError(error),
  });

  function openDrawer() {
    setOpen(true);
    void queryClient.invalidateQueries({ queryKey: NOTIFICATION_KEYS.all }); // mở chuông = làm mới
  }

  function onClickItem(item: NotificationItem) {
    if (!item.is_read) markRead.mutate(item.id);
    const href = linkFor(item, me.role === "ADMIN");
    if (href) {
      setOpen(false);
      router.push(href);
    }
  }

  const count = unread.data?.unread_count ?? 0;

  return (
    <>
      <Badge count={count} size="small" overflowCount={99}>
        <Button type="text" shape="circle" icon={<BellOutlined style={{ fontSize: 18 }} />} onClick={openDrawer} />
      </Badge>
      <Drawer
        title={`Thông báo (${count} chưa đọc)`}
        open={open}
        onClose={() => setOpen(false)}
        width={440}
        extra={
          <Button
            size="small"
            icon={<CheckOutlined />}
            disabled={count === 0}
            loading={markAll.isPending}
            onClick={() => markAll.mutate()}
          >
            Đánh dấu tất cả đã đọc
          </Button>
        }
      >
        {list.isPending ? (
          <Skeleton active paragraph={{ rows: 8 }} />
        ) : list.isError ? (
          <Empty description="Không tải được thông báo">
            <Button onClick={() => void list.refetch()}>Thử lại</Button>
          </Empty>
        ) : (
          <List
            dataSource={list.data.items}
            locale={{ emptyText: <Empty description="Chưa có thông báo" /> }}
            renderItem={(item) => (
              <List.Item
                onClick={() => onClickItem(item)}
                style={{
                  cursor: "pointer",
                  padding: "12px 8px",
                  background: item.is_read ? undefined : "#f0f7ff",
                  borderRadius: 6,
                }}
              >
                <List.Item.Meta
                  avatar={<Badge dot={!item.is_read} offset={[-2, 6]} />}
                  title={<Typography.Text strong={!item.is_read}>{item.title}</Typography.Text>}
                  description={
                    <>
                      <div>{item.message}</div>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {formatDateTime(item.created_at)}
                      </Typography.Text>
                    </>
                  }
                />
              </List.Item>
            )}
          />
        )}
      </Drawer>
    </>
  );
}
