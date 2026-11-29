import type { NextConfig } from "next";

// Ứng dụng này render toàn bộ ở trình duyệt (client components) nên dùng cấu hình mặc định.
// Không bật `cacheComponents`: khi bật, Next.js giữ trang cũ ở trạng thái ẩn (<Activity>)
// thay vì unmount, dễ gây nhầm lẫn với dialog/form cho người mới làm quen.
const nextConfig: NextConfig = {};

export default nextConfig;
