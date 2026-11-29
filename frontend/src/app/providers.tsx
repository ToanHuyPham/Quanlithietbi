"use client";

// Gói toàn bộ ứng dụng: Ant Design (tiếng Việt), TanStack Query, và cổng "chỉ chạy ở trình duyệt".
import "@ant-design/v5-patch-for-react-19"; // antd v5 cần bản vá này để chạy với React 19
import "@/lib/format"; // nạp dayjs locale vi + timezone

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App, ConfigProvider } from "antd";
import viVN from "antd/locale/vi_VN";
import { useState, type ReactNode } from "react";

import { FullPageSpin } from "@/components/FullPageSpin";
import { useHydrated } from "@/hooks/useSession";
import { ApiError } from "@/lib/errors";

function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: true, // quay lại tab là dữ liệu được làm mới
        staleTime: 5_000,
        // Lỗi 4xx (quyền, không tìm thấy...) thử lại cũng vô ích; chỉ thử lại 1 lần với lỗi mạng/5xx
        retry: (failureCount, error) =>
          failureCount < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
    },
  });
}

export default function Providers({ children }: { children: ReactNode }) {
  const [queryClient] = useState(createQueryClient);
  // Toàn bộ trang là client component và đọc sessionStorage, nên chỉ render sau khi đã ở trình duyệt.
  const hydrated = useHydrated();

  return (
    <ConfigProvider
      locale={viVN}
      theme={{ token: { colorPrimary: "#1f6feb", borderRadius: 6, fontSize: 14 } }}
    >
      <App>
        <QueryClientProvider client={queryClient}>{hydrated ? children : <FullPageSpin />}</QueryClientProvider>
      </App>
    </ConfigProvider>
  );
}
