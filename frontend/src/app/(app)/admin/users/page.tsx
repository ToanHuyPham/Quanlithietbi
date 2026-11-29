"use client";

import { DeleteOutlined, DownOutlined, EditOutlined, KeyOutlined, LockOutlined, PlusOutlined, UnlockOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App,
  Button,
  Card,
  DatePicker,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Skeleton,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  type MenuProps,
} from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { Suspense, useState } from "react";

import { api, unwrap, unwrapPage } from "@/api/client";
import { QK } from "@/api/hooks";
import type { UserItem } from "@/api/types";
import { useCurrentUser } from "@/components/CurrentUser";
import { PageHeader } from "@/components/PageHeader";
import { QueryState, RefreshButton } from "@/components/QueryState";
import { useApiError } from "@/hooks/useApiError";
import { useIdempotencyKey } from "@/hooks/useIdempotencyKey";
import { useInvalidate } from "@/hooks/useInvalidate";
import { useUrlQuery } from "@/hooks/useUrlQuery";
import { labelOf, ROLE } from "@/lib/labels";

const SELF_MESSAGES = {
  FORBIDDEN: "Không thể thực hiện thao tác này trên chính tài khoản của bạn.",
  CONFLICT: "Hệ thống phải còn ít nhất một Admin đang hoạt động.",
};

type UserForm = {
  username: string;
  email: string;
  full_name: string;
  department?: string;
  phone?: string;
  role: "ADMIN" | "USER";
  date_of_birth?: Dayjs | null;
  joined_at?: Dayjs | null;
  temp_password?: string;
};

function toDate(value: Dayjs | null | undefined): string | null {
  return value ? value.format("YYYY-MM-DD") : null;
}

/** Thêm (user = null) hoặc sửa tài khoản. Sửa gửi kèm version để chống ghi đè (409). */
function UserFormModal({ user, onClose }: { user: UserItem | null; onClose: () => void }) {
  const [form] = Form.useForm<UserForm>();
  const { message, modal } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const queryClient = useQueryClient();
  const idempotency = useIdempotencyKey();
  const [version, setVersion] = useState(user?.version ?? 1);

  const save = useMutation({
    mutationFn: async (values: UserForm) => {
      if (user) {
        await unwrap(
          api.PATCH("/api/v1/users/{user_id}", {
            params: { path: { user_id: user.id } },
            body: {
              email: values.email,
              full_name: values.full_name,
              department: values.department ?? null,
              phone: values.phone ?? null,
              role: values.role,
              date_of_birth: toDate(values.date_of_birth),
              joined_at: toDate(values.joined_at),
              version,
            },
          }),
        );
        return null;
      }
      const created = await unwrap(
        api.POST("/api/v1/users", {
          params: { header: { "Idempotency-Key": idempotency.key } },
          body: {
            username: values.username,
            email: values.email,
            full_name: values.full_name,
            department: values.department ?? null,
            phone: values.phone ?? null,
            role: values.role,
            date_of_birth: toDate(values.date_of_birth),
            joined_at: toDate(values.joined_at),
            temp_password: values.temp_password?.trim() || null,
          },
        }),
      );
      return created.temp_password;
    },
    onSuccess: async (tempPassword) => {
      await invalidate(QK.users, QK.directory, QK.logs);
      onClose();
      if (tempPassword) {
        modal.success({
          title: "Đã tạo tài khoản",
          content: (
            <>
              Mật khẩu tạm: <Typography.Text copyable code>{tempPassword}</Typography.Text>
              <br />
              Người dùng phải đổi mật khẩu ở lần đăng nhập đầu tiên.
            </>
          ),
        });
      } else {
        message.success("Đã cập nhật tài khoản");
      }
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: { ...SELF_MESSAGES, CONFLICT: "Username/email đã tồn tại hoặc hệ thống phải còn ít nhất một Admin." },
        onReload: async () => {
          if (!user) return;
          const fresh = await queryClient.fetchQuery({
            queryKey: [...QK.users, "detail", user.id],
            queryFn: () => unwrap(api.GET("/api/v1/users/{user_id}", { params: { path: { user_id: user.id } } })),
          });
          form.setFieldsValue({
            email: fresh.email,
            full_name: fresh.full_name,
            department: fresh.department ?? undefined,
            phone: fresh.phone ?? undefined,
            role: fresh.role === "ADMIN" ? "ADMIN" : "USER",
            date_of_birth: fresh.date_of_birth ? dayjs(fresh.date_of_birth) : null,
            joined_at: fresh.joined_at ? dayjs(fresh.joined_at) : null,
          });
          setVersion(fresh.version);
        },
      }),
  });

  return (
    <Modal
      open
      width={640}
      title={user ? `Sửa tài khoản ${user.username}` : "Thêm tài khoản"}
      okText={user ? "Lưu" : "Tạo tài khoản"}
      cancelText="Hủy"
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={save.isPending}
    >
      <Form<UserForm>
        form={form}
        layout="vertical"
        onFinish={(values) => save.mutate(values)}
        initialValues={
          user
            ? {
                username: user.username,
                email: user.email,
                full_name: user.full_name,
                department: user.department ?? undefined,
                phone: user.phone ?? undefined,
                role: user.role === "ADMIN" ? "ADMIN" : "USER",
                date_of_birth: user.date_of_birth ? dayjs(user.date_of_birth) : null,
                joined_at: user.joined_at ? dayjs(user.joined_at) : null,
              }
            : { role: "USER" }
        }
      >
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", columnGap: 12 }}>
          <Form.Item
            name="username"
            label="Username"
            rules={[
              { required: true, message: "Nhập username" },
              { min: 3, message: "Tối thiểu 3 ký tự" },
              { pattern: /^[a-zA-Z0-9_.-]+$/, message: "Chỉ dùng chữ không dấu, số, . _ -" },
            ]}
          >
            <Input disabled={user !== null} />
          </Form.Item>
          <Form.Item name="email" label="Email" rules={[{ required: true, type: "email", message: "Email không hợp lệ" }]}>
            <Input />
          </Form.Item>
          <Form.Item name="full_name" label="Họ tên" rules={[{ required: true, message: "Nhập họ tên" }]}>
            <Input />
          </Form.Item>
          <Form.Item name="department" label="Phòng ban">
            <Input />
          </Form.Item>
          <Form.Item name="phone" label="Điện thoại">
            <Input />
          </Form.Item>
          <Form.Item name="role" label="Vai trò">
            <Select
              options={[
                { value: "USER", label: "Nhân viên" },
                { value: "ADMIN", label: "Admin" },
              ]}
            />
          </Form.Item>
          <Form.Item name="date_of_birth" label="Ngày sinh">
            <DatePicker format="DD/MM/YYYY" style={{ width: "100%" }} />
          </Form.Item>
          <Form.Item name="joined_at" label="Ngày vào làm">
            <DatePicker format="DD/MM/YYYY" style={{ width: "100%" }} />
          </Form.Item>
          {user === null ? (
            <Form.Item
              name="temp_password"
              label="Mật khẩu tạm (bỏ trống = mặc định)"
              rules={[{ min: 8, message: "Tối thiểu 8 ký tự" }]}
            >
              <Input.Password autoComplete="new-password" />
            </Form.Item>
          ) : null}
        </div>
      </Form>
    </Modal>
  );
}

function UsersPageInner() {
  const me = useCurrentUser();
  const url = useUrlQuery();
  const search = url.get("q");
  const role = url.get("role");
  const active = url.get("active");
  const page = Number(url.get("page")) || 1;
  const { modal, message } = App.useApp();
  const handleError = useApiError();
  const invalidate = useInvalidate();
  const [editing, setEditing] = useState<UserItem | null | "new">(null);

  const query = {
    search: search || null,
    role: role || null,
    is_active: active === "" ? null : active === "1",
    page,
    page_size: 10,
    sort_by: "username",
    sort_order: "asc" as const,
  };
  const users = useQuery({
    queryKey: [...QK.users, "list", query],
    queryFn: () => unwrapPage(api.GET("/api/v1/users", { params: { query } })),
    placeholderData: keepPreviousData,
  });

  const action = useMutation({
    mutationFn: async (vars: { kind: "lock" | "unlock" | "reset" | "delete"; user: UserItem }) => {
      const path = { user_id: vars.user.id };
      if (vars.kind === "lock") return unwrap(api.POST("/api/v1/users/{user_id}/lock", { params: { path } }));
      if (vars.kind === "unlock") return unwrap(api.POST("/api/v1/users/{user_id}/unlock", { params: { path } }));
      if (vars.kind === "delete") return unwrap(api.DELETE("/api/v1/users/{user_id}", { params: { path } }));
      return unwrap(api.POST("/api/v1/users/{user_id}/reset-password", { params: { path } }));
    },
    onSuccess: async (result, vars) => {
      await invalidate(QK.users, QK.directory, QK.devices, QK.assignments, QK.logs);
      if (vars.kind === "reset" && typeof result === "object" && result !== null && "temp_password" in result) {
        modal.success({
          title: `Mật khẩu tạm của ${vars.user.username}`,
          content: (
            <>
              <Typography.Text copyable code>
                {String(result.temp_password)}
              </Typography.Text>
              <br />
              Gửi cho người dùng; họ phải đổi mật khẩu khi đăng nhập.
            </>
          ),
        });
      } else {
        message.success("Đã cập nhật tài khoản");
      }
    },
    onError: (error) => handleError(error, { messages: SELF_MESSAGES }),
  });

  function ask(kind: "lock" | "unlock" | "reset" | "delete", user: UserItem) {
    const texts = {
      lock: {
        title: `Khóa tài khoản ${user.username}?`,
        content: "Người dùng bị đăng xuất ngay và mọi thiết bị đang giữ sẽ được thu hồi về kho.",
        ok: "Khóa",
      },
      unlock: { title: `Mở khóa ${user.username}?`, content: "Người dùng có thể đăng nhập lại.", ok: "Mở khóa" },
      reset: {
        title: `Reset mật khẩu ${user.username}?`,
        content: "Hệ thống tạo mật khẩu tạm mới và đăng xuất người dùng khỏi mọi phiên.",
        ok: "Reset",
      },
      delete: {
        title: `Xóa tài khoản ${user.username}?`,
        content: "Tài khoản bị xóa mềm, thiết bị đang giữ được thu hồi. Không thể hoàn tác trên giao diện.",
        ok: "Xóa",
      },
    }[kind];
    modal.confirm({
      title: texts.title,
      content: texts.content,
      okText: texts.ok,
      cancelText: "Hủy",
      okButtonProps: { danger: kind !== "unlock" },
      onOk: () => action.mutateAsync({ kind, user }).catch(() => undefined),
    });
  }

  return (
    <>
      <PageHeader
        title="Tài khoản"
        extra={
          <>
            <RefreshButton onClick={() => users.refetch()} loading={users.isFetching} />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>
              Thêm tài khoản
            </Button>
          </>
        }
      />
      <Card>
        <Space wrap style={{ marginBottom: 16 }}>
          <Input.Search
            key={search}
            allowClear
            defaultValue={search}
            placeholder="Tìm username, họ tên, email..."
            style={{ width: 300 }}
            onSearch={(value) => url.set({ q: value.trim(), page: null })}
          />
          <Select
            allowClear
            placeholder="Vai trò"
            style={{ width: 150 }}
            value={role || undefined}
            onChange={(value: string | undefined) => url.set({ role: value ?? null, page: null })}
            options={[
              { value: "ADMIN", label: "Admin" },
              { value: "USER", label: "Nhân viên" },
            ]}
          />
          <Select
            allowClear
            placeholder="Trạng thái"
            style={{ width: 160 }}
            value={active || undefined}
            onChange={(value: string | undefined) => url.set({ active: value ?? null, page: null })}
            options={[
              { value: "1", label: "Đang hoạt động" },
              { value: "0", label: "Đã khóa" },
            ]}
          />
        </Space>
        <QueryState isPending={users.isPending} isError={users.isError} error={users.error} onRetry={() => users.refetch()}>
          <Table<UserItem>
            rowKey="id"
            dataSource={users.data?.items ?? []}
            loading={users.isFetching && !users.isPending}
            locale={{ emptyText: <Empty description="Không có tài khoản phù hợp" /> }}
            pagination={{
              current: page,
              pageSize: 10,
              total: users.data?.meta.total ?? 0,
              showTotal: (total) => `${total} tài khoản`,
              onChange: (next) => url.set({ page: next === 1 ? null : next }),
            }}
            columns={[
              {
                title: "Tài khoản",
                render: (_, u) => (
                  <Space direction="vertical" size={0}>
                    <Typography.Text strong>
                      {u.full_name} {u.id === me.id ? <Tag>Bạn</Tag> : null}
                    </Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {u.username} · {u.email}
                    </Typography.Text>
                  </Space>
                ),
              },
              { title: "Phòng ban", dataIndex: "department", width: 180, render: (v: string | null) => v ?? "—" },
              {
                title: "Vai trò",
                dataIndex: "role",
                width: 110,
                render: (v: string) => <Tag color={labelOf(ROLE, v).color}>{labelOf(ROLE, v).text}</Tag>,
              },
              {
                title: "Trạng thái",
                width: 170,
                render: (_, u) => (
                  <Space size={4} wrap>
                    {u.is_active ? <Tag color="green">Hoạt động</Tag> : <Tag color="red">Đã khóa</Tag>}
                    {u.must_change_password ? <Tag color="gold">Chưa đổi MK</Tag> : null}
                  </Space>
                ),
              },
              { title: "Thiết bị", width: 90, render: (_, u) => u.assigned_devices_count ?? 0 },
              {
                title: "",
                width: 170,
                render: (_, u) => {
                  const isSelf = u.id === me.id;
                  const items: MenuProps["items"] = [
                    u.is_active
                      ? { key: "lock", icon: <LockOutlined />, label: "Khóa", danger: true, disabled: isSelf, onClick: () => ask("lock", u) }
                      : { key: "unlock", icon: <UnlockOutlined />, label: "Mở khóa", onClick: () => ask("unlock", u) },
                    { key: "reset", icon: <KeyOutlined />, label: "Reset mật khẩu", onClick: () => ask("reset", u) },
                    { type: "divider" },
                    { key: "delete", icon: <DeleteOutlined />, label: "Xóa", danger: true, disabled: isSelf, onClick: () => ask("delete", u) },
                  ];
                  return (
                    <Space size={4}>
                      <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(u)}>
                        Sửa
                      </Button>
                      <Tooltip title={isSelf ? "Không thể tự khóa/xóa chính mình" : undefined}>
                        <Dropdown menu={{ items }} trigger={["click"]}>
                          <Button size="small" loading={action.isPending && action.variables?.user.id === u.id}>
                            Thao tác <DownOutlined />
                          </Button>
                        </Dropdown>
                      </Tooltip>
                    </Space>
                  );
                },
              },
            ]}
          />
        </QueryState>
      </Card>
      {editing !== null ? <UserFormModal user={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
    </>
  );
}

export default function AdminUsersPage() {
  return (
    <Suspense fallback={<Skeleton active />}>
      <UsersPageInner />
    </Suspense>
  );
}
