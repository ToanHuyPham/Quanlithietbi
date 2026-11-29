# Backend gaps (phát hiện khi làm frontend)

Đối chiếu `GET /openapi.json` với từng màn hình. Frontend **không sửa backend**; mỗi mục ghi
cách frontend đang tạm xử lý.

## 1. Biên bản bàn giao không kèm tên người / thiết bị
- Màn hình / tính năng: `/admin/handovers`, tab "Lịch sử bàn giao" của thiết bị, `/me/history`
- Cần: `HandoverReportOut` có thêm `from_username`, `to_username`, `device_name`, `device_asset_tag`
- Hiện trạng backend: chỉ có `from_user_id`, `to_user_id`, `device_id` (`app/modules/assignments/schemas.py`)
- Tạm thời ở frontend: Admin ghép tên từ `GET /users` + `GET /devices`; User ghép từ `GET /users/directory`
  và `GET /assignments` (assignment có sẵn `device_name`, `device_asset_tag`).

## 2. Không lọc biên bản bàn giao theo thiết bị
- Màn hình / tính năng: tab "Lịch sử bàn giao" trong chi tiết thiết bị
- Cần: `GET /handovers?device_id=...`
- Hiện trạng backend: `GET /handovers` chỉ lọc `status`; `GET /assignments?device_id=` thì có
- Tạm thời ở frontend: timeline dựng từ `GET /assignments?device_id=`; biên bản và file đính kèm lấy bằng cách
  tải các trang `GET /handovers` (tối đa 100/trang) rồi lọc `device_id` ở client.

## 3. Header `Retry-After` không đọc được từ trình duyệt
- Màn hình / tính năng: `/login` đếm ngược khi bị 429
- Cần: CORS `expose_headers` có `Retry-After`
- Hiện trạng backend: `expose_headers=["X-Request-ID"]` (`app/main.py`)
- Tạm thời ở frontend: đọc `error.details.retry_after_seconds` trong body (backend có gửi).

## 4. `min_threshold` của vật tư không có trong danh sách model
- Màn hình / tính năng: `/admin/inventory` (cảnh báo dưới ngưỡng cho mọi vật tư)
- Cần: `DeviceModelOut.min_threshold` (hoặc `GET /stock-items`)
- Hiện trạng backend: chỉ `DashboardSummaryOut.low_stock_items` có `min_threshold`, và chỉ cho model đã dưới ngưỡng
- Tạm thời ở frontend: lấy ngưỡng từ `low_stock_items` của `/dashboard/summary`; model không dưới ngưỡng hiển thị "—".

## 5. Không có danh sách "mượn quá hạn" / lọc thiết bị "sắp hết bảo hành"
- Màn hình / tính năng: bấm thẻ trên `/admin/dashboard`
- Cần: `GET /handovers?overdue=true`, `GET /devices?warranty_within_days=30`
- Hiện trạng backend: dashboard chỉ trả số đếm
- Tạm thời ở frontend: thẻ bảo hành mở `/admin/devices` sắp xếp `warranty_expire_at` tăng dần;
  thẻ mượn quá hạn mở `/admin/handovers?tab=overdue` (lọc LOAN có `due_at` < hiện tại và assignment còn mở).

## 6. User không biết model ASSET còn máy trong kho hay không
- Màn hình / tính năng: `/me/requests` (hiện "còn hàng / hết hàng")
- Cần: `DeviceModelOut.available_count` cho ASSET
- Hiện trạng backend: `stock_quantity` chỉ có với CONSUMABLE; User chỉ thấy thiết bị mình đang giữ
- Tạm thời ở frontend: ASSET hiển thị "Không rõ tồn kho" (vẫn cho gửi).

## 7. `RequestOut` / `StockMovementOut` / `AuditLogOut` chỉ có id người
- Màn hình / tính năng: `/admin/requests`, sổ cái kho, `/admin/logs`
- Cần: `requester_username`, `actor_username`, tên model trong `items`
- Hiện trạng backend: chỉ có `requester_id`, `actor_id`, `model_id`
- Tạm thời ở frontend: ghép từ `GET /users` (page_size 100) và `GET /device-models`.

## 8. `AuthMeOut` không có `version`
- Màn hình / tính năng: tự sửa hồ sơ (`PATCH /users/me` bắt buộc `version`)
- Cần: `AuthMeOut.version`
- Hiện trạng backend: `GET /users/{id}` (có version) chỉ dành cho Admin
- Tạm thời ở frontend: chưa làm màn hình tự sửa hồ sơ (không nằm trong phạm vi).

## 9. `before_json` / `after_json` là chuỗi JSON
- Màn hình / tính năng: diff trong `/admin/logs` và tab "Nhật ký thay đổi"
- Cần: trả object thay vì chuỗi (tiện hơn, không bắt buộc)
- Tạm thời ở frontend: `JSON.parse` an toàn rồi so sánh từng khóa.
