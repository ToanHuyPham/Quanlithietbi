"use client";

import { LockOutlined, UserOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, clearLogoutReason, peekLogoutReason, unwrap } from "@/api/client";
import { fetchMe, homePath, ME_QUERY_KEY } from "@/hooks/useMe";
import { applyFieldErrors } from "@/hooks/useApiError";
import { describeError, retryAfterSeconds } from "@/lib/errors";
import { getSession, setSession } from "@/lib/session";

type LoginForm = { username: string; password: string };

export default function LoginPage() {
  const [form] = Form.useForm<LoginForm>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [errorText, setErrorText] = useState<string | null>(null);
  const [waitSeconds, setWaitSeconds] = useState(0); // đếm ngược khi bị 429
  // Lý do bị đăng xuất tự động (hết hạn phiên, bị khóa...) do api/client.ts ghi lại
  const [logoutReason] = useState(peekLogoutReason);

  useEffect(() => {
    clearLogoutReason();
  }, []);

  // Mở /login khi tab này đã đăng nhập sẵn -> về trang chủ (chỉ kiểm tra lúc mở trang)
  const [alreadyLoggedIn] = useState(() => getSession() !== null);
  useEffect(() => {
    if (alreadyLoggedIn) router.replace("/");
  }, [alreadyLoggedIn, router]);

  // Đếm ngược theo Retry-After: mỗi giây giảm 1
  useEffect(() => {
    if (waitSeconds <= 0) return;
    const timer = window.setTimeout(() => setWaitSeconds((s) => s - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [waitSeconds]);

  const login = useMutation({
    mutationFn: (values: LoginForm) => unwrap(api.POST("/api/v1/auth/login", { body: values })),
    onSuccess: async (tokens) => {
      queryClient.clear();
      setSession({ accessToken: tokens.access_token, refreshToken: tokens.refresh_token });
      const me = await queryClient.fetchQuery({ queryKey: ME_QUERY_KEY, queryFn: fetchMe });
      router.replace(me.must_change_password ? "/change-password" : homePath(me.role));
    },
    onError: (error) => {
      const seconds = retryAfterSeconds(error);
      if (seconds) setWaitSeconds(seconds);
      applyFieldErrors(form, error);
      setErrorText(describeError(error).message);
    },
  });

  return (
    <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
      <Card style={{ width: 420 }}>
        <Typography.Title level={3} style={{ textAlign: "center", marginTop: 0 }}>
          Quản lý thiết bị IT
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ textAlign: "center" }}>
          Đăng nhập để tiếp tục
        </Typography.Paragraph>

        {logoutReason && !errorText ? (
          <Alert type="info" showIcon message={logoutReason} style={{ marginBottom: 16 }} />
        ) : null}
        {errorText ? (
          <Alert
            type="error"
            showIcon
            message={errorText}
            description={waitSeconds > 0 ? `Vui lòng thử lại sau ${waitSeconds} giây.` : undefined}
            style={{ marginBottom: 16 }}
          />
        ) : null}

        <Form<LoginForm>
          form={form}
          layout="vertical"
          onFinish={(values) => {
            setErrorText(null);
            login.mutate(values);
          }}
          requiredMark={false}
        >
          <Form.Item name="username" label="Tên đăng nhập" rules={[{ required: true, message: "Nhập tên đăng nhập" }]}>
            <Input prefix={<UserOutlined />} autoFocus autoComplete="username" />
          </Form.Item>
          <Form.Item name="password" label="Mật khẩu" rules={[{ required: true, message: "Nhập mật khẩu" }]}>
            <Input.Password prefix={<LockOutlined />} autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={login.isPending} disabled={waitSeconds > 0}>
            {waitSeconds > 0 ? `Thử lại sau ${waitSeconds}s` : "Đăng nhập"}
          </Button>
        </Form>
      </Card>
    </div>
  );
}
