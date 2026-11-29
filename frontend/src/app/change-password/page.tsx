"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Flex, Form, Input, Typography } from "antd";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { api, unwrap } from "@/api/client";
import { FullPageSpin } from "@/components/FullPageSpin";
import { useApiError } from "@/hooks/useApiError";
import { fetchMe, homePath, ME_QUERY_KEY, useMe } from "@/hooks/useMe";
import { useSession } from "@/hooks/useSession";
import { setSession } from "@/lib/session";

type ChangePasswordForm = { current_password: string; new_password: string; confirm: string };

/**
 * Đổi mật khẩu. Nếu must_change_password = true thì đây là trang DUY NHẤT vào được
 * (RequireAuth ép về đây). Đổi xong backend thu hồi mọi token, nên ta đăng nhập lại
 * bằng mật khẩu mới để người dùng không phải gõ lại.
 */
export default function ChangePasswordPage() {
  const [form] = Form.useForm<ChangePasswordForm>();
  const session = useSession();
  const me = useMe();
  const router = useRouter();
  const queryClient = useQueryClient();
  const handleError = useApiError();

  useEffect(() => {
    if (session === null) router.replace("/login");
  }, [session, router]);

  const change = useMutation({
    mutationFn: async (values: ChangePasswordForm) => {
      if (!me.data) throw new Error("missing user");
      const username = me.data.username;
      await unwrap(
        api.POST("/api/v1/auth/change-password", {
          body: { current_password: values.current_password, new_password: values.new_password },
        }),
      );
      // Token cũ đã bị thu hồi -> đăng nhập lại bằng mật khẩu mới
      return unwrap(api.POST("/api/v1/auth/login", { body: { username, password: values.new_password } }));
    },
    onSuccess: async (tokens) => {
      setSession({ accessToken: tokens.access_token, refreshToken: tokens.refresh_token });
      const fresh = await queryClient.fetchQuery({ queryKey: ME_QUERY_KEY, queryFn: fetchMe });
      router.replace(homePath(fresh.role));
    },
    onError: (error) =>
      handleError(error, {
        form,
        messages: { INVALID_CREDENTIALS: "Mật khẩu hiện tại không đúng.", VALIDATION_ERROR: "Mật khẩu mới chưa hợp lệ." },
      }),
  });

  if (!me.data) return <FullPageSpin />;
  const forced = me.data.must_change_password;

  return (
    <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Card style={{ width: 460 }}>
        <Typography.Title level={3} style={{ marginTop: 0 }}>
          Đổi mật khẩu
        </Typography.Title>
        <Typography.Paragraph type="secondary">Tài khoản: {me.data.username}</Typography.Paragraph>
        {forced ? (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
            message="Bạn đang dùng mật khẩu tạm"
            description="Cần đổi mật khẩu trước khi sử dụng hệ thống."
          />
        ) : null}

        <Form<ChangePasswordForm> form={form} layout="vertical" onFinish={(values) => change.mutate(values)}>
          <Form.Item name="current_password" label="Mật khẩu hiện tại" rules={[{ required: true, message: "Nhập mật khẩu hiện tại" }]}>
            <Input.Password autoComplete="current-password" autoFocus />
          </Form.Item>
          <Form.Item
            name="new_password"
            label="Mật khẩu mới"
            rules={[
              { required: true, message: "Nhập mật khẩu mới" },
              { min: 8, message: "Tối thiểu 8 ký tự" },
              ({ getFieldValue }) => ({
                validator: (_, value) =>
                  value && value === getFieldValue("current_password")
                    ? Promise.reject(new Error("Mật khẩu mới phải khác mật khẩu hiện tại"))
                    : Promise.resolve(),
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            name="confirm"
            label="Nhập lại mật khẩu mới"
            dependencies={["new_password"]}
            rules={[
              { required: true, message: "Nhập lại mật khẩu mới" },
              ({ getFieldValue }) => ({
                validator: (_, value) =>
                  !value || value === getFieldValue("new_password")
                    ? Promise.resolve()
                    : Promise.reject(new Error("Mật khẩu nhập lại không khớp")),
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Flex gap={8} justify="flex-end">
            {!forced ? <Button onClick={() => router.back()}>Quay lại</Button> : null}
            <Button type="primary" htmlType="submit" loading={change.isPending}>
              Đổi mật khẩu
            </Button>
          </Flex>
        </Form>
      </Card>
    </div>
  );
}
