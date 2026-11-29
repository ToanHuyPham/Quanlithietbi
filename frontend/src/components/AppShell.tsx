"use client";

import {
  AppstoreOutlined,
  AuditOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  DownOutlined,
  FileProtectOutlined,
  HistoryOutlined,
  KeyOutlined,
  LaptopOutlined,
  LogoutOutlined,
  ShoppingCartOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { Avatar, Dropdown, Layout, Menu, Space, Tag, Typography, type MenuProps } from "antd";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { useLogout } from "@/hooks/useLogout";
import { labelOf, ROLE } from "@/lib/labels";
import { useCurrentUser } from "./CurrentUser";
import { NotificationBell } from "./NotificationBell";

const ADMIN_MENU = [
  { key: "/admin/dashboard", icon: <DashboardOutlined />, label: "Tổng quan" },
  { key: "/admin/devices", icon: <LaptopOutlined />, label: "Thiết bị" },
  { key: "/admin/inventory", icon: <DatabaseOutlined />, label: "Kho vật tư" },
  { key: "/admin/requests", icon: <ShoppingCartOutlined />, label: "Yêu cầu cấp phát" },
  { key: "/admin/handovers", icon: <FileProtectOutlined />, label: "Biên bản bàn giao" },
  { key: "/admin/users", icon: <TeamOutlined />, label: "Tài khoản" },
  { key: "/admin/logs", icon: <AuditOutlined />, label: "Nhật ký" },
];

const USER_MENU = [
  { key: "/me/devices", icon: <AppstoreOutlined />, label: "Thiết bị của tôi" },
  { key: "/me/history", icon: <HistoryOutlined />, label: "Lịch sử bàn giao" },
  { key: "/me/requests", icon: <ShoppingCartOutlined />, label: "Yêu cầu của tôi" },
];

/** Khung trang: menu bên trái theo vai trò + thanh trên có chuông thông báo và menu người dùng. */
export function AppShell({ children }: { children: ReactNode }) {
  const me = useCurrentUser();
  const pathname = usePathname();
  const router = useRouter();
  const logout = useLogout();

  // Ẩn menu theo role chỉ là UX; quyền thật do backend kiểm tra.
  const menu = me.role === "ADMIN" ? ADMIN_MENU : USER_MENU;
  const selected = menu.find((item) => pathname.startsWith(item.key))?.key;

  const userMenu: MenuProps["items"] = [
    { key: "pw", icon: <KeyOutlined />, label: "Đổi mật khẩu", onClick: () => router.push("/change-password") },
    { type: "divider" },
    { key: "logout", icon: <LogoutOutlined />, label: "Đăng xuất", danger: true, onClick: () => void logout() },
  ];
  const role = labelOf(ROLE, me.role);

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={232} theme="light" style={{ borderRight: "1px solid #f0f0f0" }}>
        <div style={{ height: 64, display: "flex", alignItems: "center", padding: "0 20px", gap: 10 }}>
          <LaptopOutlined style={{ fontSize: 22, color: "#1f6feb" }} />
          <Typography.Text strong style={{ fontSize: 16 }}>
            Quản lý thiết bị IT
          </Typography.Text>
        </div>
        <Menu
          mode="inline"
          selectedKeys={selected ? [selected] : []}
          style={{ borderInlineEnd: "none" }}
          items={menu.map((item) => ({
            key: item.key,
            icon: item.icon,
            label: <Link href={item.key}>{item.label}</Link>,
          }))}
        />
      </Layout.Sider>
      <Layout>
        <Layout.Header
          style={{
            background: "#fff",
            padding: "0 24px",
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: 20,
            borderBottom: "1px solid #f0f0f0",
          }}
        >
          <NotificationBell />
          <Dropdown menu={{ items: userMenu }} trigger={["click"]}>
            <Space style={{ cursor: "pointer" }}>
              <Avatar style={{ background: "#1f6feb" }}>{me.full_name.charAt(0).toUpperCase()}</Avatar>
              <span>{me.full_name}</span>
              <Tag color={role.color}>{role.text}</Tag>
              <DownOutlined style={{ fontSize: 10 }} />
            </Space>
          </Dropdown>
        </Layout.Header>
        <Layout.Content style={{ padding: 24 }}>{children}</Layout.Content>
      </Layout>
    </Layout>
  );
}
