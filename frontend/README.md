# Frontend – Quản lý thiết bị IT nội bộ

Giao diện web cho backend FastAPI trong thư mục gốc. Dùng cho LAB/demo trên máy tính (màn hình ≥ 1280px).

| Thành phần | Công nghệ |
| :--- | :--- |
| Khung | Next.js 16 (App Router) + TypeScript, toàn bộ trang là client component |
| Giao diện | Ant Design 5 (`vi_VN`), `@ant-design/nextjs-registry`, `@ant-design/v5-patch-for-react-19` |
| Gọi API | TanStack Query + `openapi-fetch`; type sinh từ `/openapi.json` bằng `openapi-typescript` |
| Thời gian | dayjs (locale `vi`), hiển thị `DD/MM/YYYY HH:mm` theo giờ Việt Nam (backend lưu UTC) |

## 1. Cài đặt

Yêu cầu: Node.js ≥ 20.9 và backend đang chạy ở `http://127.0.0.1:8000`.

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
```

## 2. Biến môi trường

| Biến | Mặc định | Ý nghĩa |
| :--- | :--- | :--- |
| `NEXT_PUBLIC_API_URL` | `http://127.0.0.1:8000` | URL backend, không có `/` ở cuối |

Backend chỉ cho phép CORS từ `http://localhost:3000`, vì vậy hãy mở frontend bằng **`localhost`** (không phải `127.0.0.1`) và giữ cổng 3000.

## 3. Chạy

```powershell
npm run dev        # http://localhost:3000
npm run gen:api    # sinh lại src/api/schema.d.ts từ backend đang chạy (khi API thay đổi)
```

Kiểm tra trước khi nộp (PowerShell 5.1 không có `&&`):

```powershell
npm run lint; if ($?) { npm run build }
```

## 4. Tài khoản demo

Tạo dữ liệu demo ở thư mục gốc: `.\.venv\Scripts\python.exe -m app.db.seed_demo --reset` (tắt backend trước).

| Username | Mật khẩu | Vai trò | Ghi chú |
| :--- | :--- | :--- | :--- |
| `admin` | `Admin@123456` | Admin | Trang chủ: `/admin/dashboard` |
| `alice`, `bob`, `charlie`, `dung`, `em.hoang`, `phuong`, `giang`, `hung` | `User@123456` | Nhân viên | Trang chủ: `/me/devices` |
| `newbie` | `Newbie@123456` | Nhân viên | Bị ép đổi mật khẩu lần đầu |
| `tuan` | `User@123456` | Nhân viên | Đã bị khóa, không đăng nhập được |

Mẹo demo: mở 3 tab, đăng nhập 3 tài khoản khác nhau (ví dụ `admin`, `alice`, `giang`). Mỗi tab là một phiên riêng.

## 5. Phiên đăng nhập và đánh đổi bảo mật

- `access_token` và `refresh_token` lưu trong **sessionStorage**: mỗi tab có phiên riêng, đóng tab là mất phiên, không dùng cookie.
- Mọi request đi qua **một API client duy nhất** (`src/api/client.ts`): tự gắn `Authorization`. Gặp `401 TOKEN_EXPIRED` thì gọi `/auth/refresh` **một lần duy nhất** (các request đồng thời chờ chung lần refresh đó), rồi gửi lại request. Refresh thất bại, hoặc gặp 401 khác (bị khóa, token bị thu hồi), thì xóa phiên và quay về `/login` kèm lý do.
- Sau đăng nhập gọi `/auth/me`: nếu `must_change_password = true` thì chỉ vào được `/change-password`.
- Ẩn menu theo vai trò **chỉ là trải nghiệm**; quyền thật do backend kiểm tra (sai vai trò thì trang hiện 403).

**Đánh đổi của sessionStorage** (chấp nhận được cho LAB, cần xem lại khi chạy thật):

| | sessionStorage (đang dùng) | Cookie `HttpOnly` |
| :--- | :--- | :--- |
| XSS | JavaScript độc hại đọc được token, **rủi ro chính** | JavaScript không đọc được token |
| CSRF | Không bị, vì token không tự gửi kèm | Cần `SameSite` / CSRF token |
| Nhiều phiên trên một trình duyệt | Có, mỗi tab một phiên | Không, cookie dùng chung mọi tab |

Giảm rủi ro: access token sống 15 phút, refresh token được xoay vòng (dùng một lần), đăng xuất sẽ thu hồi refresh token ở backend, và giao diện không chèn HTML thô từ dữ liệu. Khi triển khai thật nên chuyển sang cookie `HttpOnly` + `SameSite=Strict` (qua một lớp BFF).

## 6. Cấu trúc thư mục

```
src/
  api/          client.ts (API client + refresh), schema.d.ts (sinh tự động), types.ts, hooks.ts (truy vấn dùng chung)
  app/
    login/, change-password/        trang ngoài khung
    (app)/layout.tsx                 bắt buộc đăng nhập + khung menu
    (app)/admin/...                  dashboard, devices, inventory, requests, handovers, users, logs
    (app)/me/...                     devices, history, requests
  components/   AppShell, NotificationBell, HandoverWizard, HandoverTimeline, AuditDiff, QueryState...
  hooks/        useApiError, useIdempotencyKey, useSession, useMe, useUrlQuery...
  lib/          errors.ts (bảng mã lỗi -> tiếng Việt + hành động), labels.ts, format.ts, session.ts, download.ts
```

## 7. Quy ước quan trọng

- **Lỗi**: một file duy nhất, `src/lib/errors.ts`, ánh xạ `error.code` sang thông báo tiếng Việt và hành động (tải lại, mở hộp thoại xung đột, về trang đăng nhập...). Lỗi 422 được gắn vào đúng ô nhập của form.
- **Đồng thời**: sửa thiết bị, tài khoản hay kho đều gửi kèm `version`. Gặp `409 OPTIMISTIC_LOCK_CONFLICT` thì hiện hộp thoại "Dữ liệu đã bị người khác cập nhật" kèm nút *Tải lại*. Các 409 tranh chấp khác (thiết bị vừa được cấp, biên bản đã được xử lý...) thì tự tải lại và nói rõ chuyện gì đã xảy ra.
- **Idempotency-Key**: sinh một lần khi mở form (tạo yêu cầu, bàn giao, cấp phát, nhập kho, tạo thiết bị, tạo tài khoản) và dùng lại nếu bấm gửi lại.
- **Tải tệp đính kèm**: gọi `fetch` có token, nhận blob rồi mới mở hoặc tải. Không dùng `<a href>` vì thẻ này không gửi được token.
- **Cập nhật dữ liệu**: không polling. Dữ liệu được làm mới khi quay lại tab (`refetchOnWindowFocus`), khi bấm nút *Làm mới*, và sau mỗi thao tác ghi (invalidate). Badge thông báo làm mới khi chuyển trang, khi focus tab và khi mở chuông.
- Chỗ backend còn thiếu và cách frontend tạm xử lý: xem [`docs/backend-gaps.md`](../docs/backend-gaps.md).
