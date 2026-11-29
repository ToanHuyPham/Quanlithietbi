# Hệ thống Quản lý Thiết bị IT Nội bộ (Backend)

Backend API cho hệ thống **Quản lý thiết bị IT nội bộ** (quy mô vài trăm đến vài nghìn nhân viên), thiết kế theo kiến trúc **Modular Monolith** ưu tiên tính đơn giản, dễ đọc, dễ bảo trì, và **đúng đắn tuyệt đối khi nhiều người thao tác đồng thời** trên SQLite.

---

## Công nghệ sử dụng

| Thành phần | Công nghệ | Vai trò |
| :--- | :--- | :--- |
| **Runtime & Web Framework** | Python 3.13 + FastAPI + Pydantic v2 | REST API `/api/v1`, validate schema, tự sinh OpenAPI `/docs` |
| **Database & ORM** | SQLite (WAL mode) + SQLAlchemy 2.x + Alembic | Lưu trữ dữ liệu, migration DDL, sẵn sàng đổi sang PostgreSQL qua `DATABASE_URL` |
| **Bảo mật & Xác thực** | `argon2-cffi` (Argon2id) + `PyJWT` (HS256) | Hash mật khẩu, JWT access token ngắn hạn + refresh token rotation |
| **Job nền** | `APScheduler` (in-process) | Quét bảo hành (90/30/7 ngày), nhắc mượn quá hạn (`LOAN`), dọn dữ liệu hết hạn |
| **Upload & Lưu trữ** | `python-multipart` + `StorageBackend` | Upload biên bản bàn giao (`JPG/PNG/PDF/DOC/DOCX`), trừu tượng hóa để đổi sang S3/MinIO |
| **Kiểm thử** | `pytest` + `httpx` + `ThreadPoolExecutor` | Unit test, E2E (`kichbantest.txt`) và test đua tải đồng thời trên file SQLite thật |
| **Frontend-ready** | CORS Middleware + Error Code chuẩn | Chuẩn bị sẵn cho Next.js (kèm Postman Collection v2.1 để test thủ công) |

---

## Tổng quan chức năng theo phân hệ

1. **Auth & Bảo mật (`app/modules/auth`):**
   * Đăng nhập/Đăng xuất, làm mới token (`refresh` rotation), `GET /api/v1/auth/me` (trả đầy đủ `role`, `must_change_password`, `is_active` để Next.js điều hướng; miễn chặn khi `must_change_password = true`), tự đổi mật khẩu (`/auth/change-password`).
   * Chống dò tài khoản (so sánh hash thời gian hằng định, thông báo lỗi chung chung), rate limit theo IP & username, khóa tạm tăng dần (exponential backoff).
   * Bắt buộc đổi mật khẩu lần đầu (`must_change_password = true` -> chặn API nghiệp vụ với `403 PASSWORD_CHANGE_REQUIRED`).
2. **Users (`app/modules/users`):**
   * Admin tạo/xem/khóa/mở khóa/reset mật khẩu tạm/xóa mềm tài khoản; mật khẩu mặc định khi tạo mới là `User@123456`.
   * User tự cập nhật thông tin cá nhân (`PATCH /users/me`: `full_name`, `email`, `date_of_birth`, `phone`, `department`) có Optimistic Lock (`version`).
   * Danh bạ rút gọn (`GET /users/directory`) cho phép mọi user tra cứu đồng nghiệp để chọn người nhận khi bàn giao/cho mượn.
   * Tự động tính số lượng & danh sách thiết bị đang giữ (`assigned_devices_count`, `assigned_devices`); hỗ trợ xóa nhầm rồi tạo lại đúng `username`/`email` cũ.
3. **Devices & Consumable Stock (`app/modules/devices`):**
   * Quản lý thiết bị `ASSET` (theo dõi từng máy qua `asset_tag`, `serial_number`, `location`) và vật tư `CONSUMABLE` (`stock_items` + sổ cái `stock_movements` ghi lại mọi biến động nhập/xuất/cấp phát).
   * State machine trạng thái: `IN_STOCK -> ASSIGNED -> IN_STOCK | REPAIRING | LOST | RETIRED`, `REPAIRING -> IN_STOCK | RETIRED`.
   * Thêm 1 hoặc hàng loạt (`quantity`) không cần `model_id` (tự gắn model mặc định), phạm vi hiển thị & tìm kiếm tập trung qua `DevicesRepository.visible_devices_query(user)` (`GET /api/v1/devices?search=...` 1–100 ký tự theo `serial_number`, `asset_tag`, `name` đã escape `%`/`_`, `unassigned_only=true`), hiển thị `current_holder_username` cho Admin và ẩn thông tin nhạy cảm (`purchase_price`, `supplier`, máy người khác -> `404`) đối với User.
4. **Assignments & Handovers (`app/modules/assignments`):**
   * Lưu toàn bộ lịch sử giao - nhận ở bảng `assignments` (không bao giờ ghi đè người giữ cũ), truy vết đầy đủ chuỗi `Admin -> A -> B -> ...`. Mọi đường đóng assignment (thu hồi, đổi trạng thái máy từ `ASSIGNED`, khóa/xóa user đang giữ máy) đi qua hàm dùng chung `close_active_assignment(...)` để tự động xử lý báo cáo `PENDING_CONFIRM` thành `DISPUTED` và gửi thông báo.
   * Tải file đính kèm có xác thực & kiểm tra quyền: `GET /api/v1/attachments/{id}/download` (chỉ Admin, người giao, người nhận mới tải được; người khác nhận `404`; gắn header `X-Content-Type-Options: nosniff`).
   * User A tạo báo cáo cho User B kèm file đính kèm (`multipart/form-data`), được bảo vệ ở tầng DB bằng partial unique index `uq_handover_one_pending_per_device` (`WHERE status = 'PENDING_CONFIRM'`), hỗ trợ 2 loại:
     * `TRANSFER` (Bàn giao hẳn): Chặn chuyển tiếp từ gốc (kể cả `LOAN` mới) với `409 HANDOVER_PENDING_CONFIRM` khi còn `PENDING_CONFIRM`; chờ Admin xác nhận (`CONFIRMED`) hoặc từ chối (`DISPUTED` -> hoàn tác trả máy về cho User A nếu B vẫn đang giữ; nếu không trả `409 CONFLICT`), xác nhận trùng trả `409 HANDOVER_ALREADY_PROCESSED`, và gửi thông báo cho cả A & B. *(Lưu ý: trong lúc `PENDING_CONFIRM`, máy tạm khóa chuyển tiếp giữa user; Admin vẫn có thể thu hồi về kho qua `close_active_assignment`.)*
     * `LOAN` (Cho mượn, có thể kèm `due_at`): Tự động chấp nhận (`CONFIRMED`) ngay và gửi thông báo.
5. **Requests (`app/modules/requests`):**
   * Tách biệt **Yêu cầu** (`PENDING -> APPROVED | REJECTED -> PARTIALLY_FULFILLED -> FULFILLED | CLOSED`, hoặc `CANCELLED` bởi người tạo khi `PENDING`) khỏi **Cấp phát thực tế** (FIFO giữ nguyên `created_at` gốc, có `GET /requests/backlog` xem các item còn thiếu).
   * Trạng thái `PARTIALLY_FULFILLED` / `FULFILLED` được suy ra tự động từ `request_items` (`quantity_requested`, `quantity_fulfilled` có `CHECK(quantity_fulfilled <= quantity_requested)`) qua `state_machine.py`; Admin đóng phần còn thiếu từ `APPROVED` hoặc `PARTIALLY_FULFILLED` bằng `POST /requests/{id}/close` (`CLOSED`, không hoàn kho phần đã cấp và loại khỏi `/requests/backlog`), gửi thông báo tiến độ `"Đã cấp X/Y"`.
6. **Notifications, Dashboard & Logs (`app/modules/notifications`, `app/modules/dashboard`, `app/modules/logs`, `app/jobs`):**
   * Thông báo đa hình (`WARRANTY_EXPIRY`, `HANDOVER_NEW`, `HANDOVER_CONFIRMED`, `REQUEST_NEW`, `REQUEST_STATUS`), đếm chưa đọc, đánh dấu đã đọc.
   * Dashboard Admin (`GET /dashboard/summary`): tổng hợp thiết bị theo trạng thái, sắp hết bảo hành, yêu cầu chờ duyệt/cấp phát, khoản mượn quá hạn, vật tư dưới ngưỡng.
   * Job nền tự động: cảnh báo hết bảo hành, nhắc quá hạn `LOAN`, nhắc biên bản `PENDING_CONFIRM` quá `HANDOVER_PENDING_ALERT_DAYS` ngày (`check_pending_handovers_too_long`), dọn `idempotency_keys` / `refresh_tokens` / `login_attempts` hết hạn.
   * `auth_logs` và `audit_logs` (append-only, phân trang cursor/keyset, chỉ Admin xem).

---

## Kiến trúc & Mô hình triển khai

* **Mô hình Modular Monolith (1 process):** Toàn bộ nghiệp vụ chạy trong một ứng dụng FastAPI duy nhất (kèm `APScheduler` chạy job nền kiểm tra bảo hành hàng ngày), không tách microservices, tối ưu cho quy mô vừa và nhỏ.
* **Phân lớp trong từng module (`router -> service -> repository -> models/schemas`):**
  * `router`: Nhận request, validate input bằng Pydantic v2, kiểm tra quyền qua dependency (`get_current_user`, `require_verified_user`, `require_admin`).
  * `service`: Nơi tập trung toàn bộ logic nghiệp vụ, state machine, transaction `BEGIN IMMEDIATE`, ghi `audit_logs` và `notifications` trong cùng 1 transaction.
  * `repository`: Truy vấn DB tham số hóa qua SQLAlchemy 2.x.
* **Xử lý đồng thời trên SQLite (WAL):** Bật `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`, `synchronous=NORMAL`; mọi giao dịch ghi dùng `BEGIN IMMEDIATE` + retry khi gặp `SQLITE_BUSY`, kết hợp Optimistic Lock (`version`), Partial Unique Index, cập nhật có điều kiện và `Idempotency-Key`.
* **Sẵn sàng nâng cấp (Clean Abstractions):**
  * Đổi **SQLite -> PostgreSQL**: chỉ cần thay `DATABASE_URL` trong `.env` (các đoạn đặc thù SQLite đều đánh dấu `# SQLITE-SPECIFIC`).
  * Đổi **Local Storage -> S3/MinIO**: cài đặt lại interface `StorageBackend` trong `app/core/storage.py`.
  * Đổi **DB Rate Limit -> Redis**: cài đặt lại interface `RateLimiterBackend` trong `app/core/rate_limit.py`.

---

## Thiết kế Database & ERD (17 bảng)

```mermaid
erDiagram
    users ||--o{ refresh_tokens : has
    users ||--o{ assignments : holds_or_gives
    users ||--o{ handover_reports : submits_or_confirms
    users ||--o{ requests : creates_or_reviews
    users ||--o{ notifications : receives
    users ||--o{ audit_logs : performs
    users ||--o{ auth_logs : generates
    users ||--o{ stock_movements : records

    categories ||--o{ device_models : groups
    device_models ||--o{ devices : defines_asset
    device_models ||--o| stock_items : tracks_consumable
    device_models ||--o{ stock_movements : logs_stock
    device_models ||--o{ request_items : requested_as

    devices ||--o{ assignments : assigned_in
    devices ||--o{ handover_reports : transferred_via

    assignments ||--o| handover_reports : documented_by
    handover_reports ||--o{ attachments : has

    requests ||--o{ request_items : contains
```

### Nhiệm vụ từng bảng trong Database

| Nhóm | Bảng | Nhiệm vụ & Ràng buộc chính |
| :--- | :--- | :--- |
| **Auth & Security** | `users` | Tài khoản (`ADMIN`/`USER`), `token_version`, `must_change_password`, `version` (optimistic lock), `deleted_at`; Partial Unique Index `username`/`email` `WHERE deleted_at IS NULL` |
| | `refresh_tokens` | Lưu SHA-256 `token_hash`, `expires_at`, `revoked_at` để hỗ trợ rotation & thu hồi phiên |
| | `login_attempts` | Đếm số lần đăng nhập sai theo `ip:<addr>` / `user:<username>`, hỗ trợ rate limit & khóa tạm backoff |
| **Tài sản & Kho** | `categories` | Phân loại `ASSET` (theo dõi từng máy) hoặc `CONSUMABLE` (theo dõi theo số lượng) |
| | `device_models` | Dòng sản phẩm (`model_code` unique, `specs_json`) |
| | `devices` | Từng thiết bị `ASSET` (`asset_tag`, `serial_number` unique, `location`), `status` (`CHECK IN (...)`), `warranty_expire_at`, `version` |
| | `stock_items` | Tồn kho `CONSUMABLE` theo `model_id`, `CHECK(quantity >= 0)`, `version` |
| | `stock_movements` | Sổ cái kho (`IMPORT`, `EXPORT`, `ADJUST`, `FULFILL`, `RETURN`), lưu `quantity_delta`, `quantity_after`, `actor_id`, `reference_id` |
| **Bàn giao** | `assignments` | Lịch sử cấp phát/thu hồi/chuyển giao; Partial Unique Index `(device_id) WHERE device_id IS NOT NULL AND returned_at IS NULL` chặn 2 người giữ cùng 1 máy |
| | `handover_reports` | Biên bản bàn giao (`TRANSFER`) hoặc cho mượn (`LOAN` + `due_at`) giữa 2 user, trạng thái `PENDING_CONFIRM`/`CONFIRMED`/`DISPUTED` |
| | `attachments` | Metadata file đính kèm (tên gốc, `stored_filename` ngẫu nhiên, MIME, dung lượng) |
| **Yêu cầu** | `requests` | Phiếu yêu cầu cấp phát (`PENDING -> APPROVED | REJECTED -> PARTIALLY_FULFILLED -> FULFILLED | CLOSED`, `CANCELLED`), xử lý FIFO |
| | `request_items` | Chi tiết model, `quantity_requested`, `quantity_fulfilled` (`CHECK(quantity_fulfilled <= quantity_requested)`) |
| **Thông báo & Log** | `notifications` | Thông báo đa hình (`entity_type`, `entity_id`), chống trùng cảnh báo bảo hành qua `UNIQUE(recipient_id, dedup_key) WHERE dedup_key IS NOT NULL` |
| | `audit_logs` | Nhật ký thay đổi dữ liệu (`before_json`, `after_json`, `request_id`); có SQLite `TRIGGER` chặn `UPDATE`/`DELETE` (append-only) |
| | `auth_logs` | Nhật ký đăng nhập thành công/thất bại, đổi mật khẩu, khóa/mở khóa tài khoản |
| **Chống lặp** | `idempotency_keys` | Lưu `UNIQUE(user_id, method, path, key)` + `request_hash` + response JSON + `expires_at` để chống bấm đúp |

---

## Cấu trúc thư mục

```text
quan_li_thiet_bi/
├── alembic/                       # Migration DB (Alembic)
│   ├── versions/                  # Các phiên bản DDL (bảng, index, trigger audit_logs)
│   └── env.py
├── app/
│   ├── main.py                    # Khởi tạo FastAPI, CORS, middleware, lifespan scheduler, /health
│   ├── core/                      # Nền tảng dùng chung
│   │   ├── config.py              # Đọc biến môi trường (.env)
│   │   ├── database.py            # SQLAlchemy engine, SQLite PRAGMA, begin_immediate(), retry
│   │   ├── dependencies.py        # Xác thực JWT, kiểm tra khóa tài khoản & quyền ADMIN/USER
│   │   ├── exceptions.py          # Bảng ErrorCode chuẩn & global exception handlers
│   │   ├── idempotency.py         # Chống bấm đúp qua header Idempotency-Key
│   │   ├── middleware.py          # Gắn X-Request-ID & access log
│   │   ├── pagination.py          # Offset pagination & Cursor/keyset pagination
│   │   ├── rate_limit.py          # Interface RateLimiter + chống spam đăng nhập theo IP/User
│   │   ├── responses.py           # Format response thống nhất {success, data, meta}
│   │   ├── security.py            # Argon2id, JWT access/refresh token
│   │   └── storage.py             # Interface StorageBackend + LocalFileStorage
│   ├── db/
│   │   ├── base.py                # Gom toàn bộ models cho Alembic
│   │   └── seed.py                # Script tạo dữ liệu mẫu ban đầu
│   ├── jobs/
│   │   ├── scheduler.py           # Cấu hình APScheduler (1 process)
│   │   ├── warranty_job.py        # Job quét thiết bị sắp hết bảo hành (90/30/7 ngày)
│   │   └── maintenance_jobs.py    # Job nhắc quá hạn LOAN & dọn dữ liệu hết hạn
│   └── modules/                   # 8 module nghiệp vụ độc lập
│       ├── auth/                  # Đăng nhập, refresh token, đổi mật khẩu, logout
│       ├── users/                 # Quản lý tài khoản, danh bạ /directory, khóa/mở khóa, profile
│       ├── devices/               # Thiết bị (ASSET), tồn kho + sổ cái stock_movements, lọc unassigned_only
│       ├── assignments/           # Cấp phát, thu hồi, bàn giao/cho mượn A->B kèm file, truy vết
│       ├── requests/              # Yêu cầu cấp phát (FIFO, state_machine, PARTIALLY_FULFILLED, /backlog)
│       ├── notifications/         # Thông báo, đếm chưa đọc, đánh dấu đã đọc
│       ├── logs/                  # audit_logs (append-only) & auth_logs (cursor pagination)
│       └── dashboard/             # Thống kê tổng quan cho Admin (/dashboard/summary)
├── postman/                       # Postman Collection (v2.1) & Environment
├── scripts/
│   └── backup_sqlite.py           # Backup SQLite online an toàn cho WAL mode
├── storage/                       # Thư mục lưu file đính kèm local (gitignored)
├── tests/
│   ├── conftest.py                # Fixture DB SQLite thật (tmp_path) + tự xuất báo cáo
│   ├── unit/                      # Unit test bảo mật, phân quyền, nghiệp vụ
│   ├── concurrency/               # Test đa luồng (20 threads tranh 1 máy / 3 chuột...)
│   └── e2e/                       # Auto test đối chiếu từ kichbantest.txt
├── Dockerfile                     # Đóng gói container chạy production
├── docker-compose.yml             # Chạy FastAPI + Caddy reverse proxy HTTPS
├── Caddyfile                      # Cấu hình HTTPS tự động cho Caddy
├── kichbantest.txt                # Tài liệu kịch bản test nghiệp vụ (xem kichbantest.txt)
├── pyproject.toml
└── README.md
```

---

## Tài khoản Seed mặc định

| Role | Username | Password | Ghi chú |
| :--- | :--- | :--- | :--- |
| `ADMIN` | `admin` | `Admin@123456` | Toàn quyền quản trị, duyệt & cấp phát |
| `USER` | `alice` | `User@123456` | Nhân viên mẫu |
| `USER` | `bob` | `User@123456` | Nhân viên mẫu |
| `USER` | `charlie` | `User@123456` | Nhân viên mẫu |

---

## 1. Môi trường Terminal (Windows CMD & PowerShell)

### Bước 1: Di chuyển vào thư mục dự án
```bat
cd "c:\Users\toanh\OneDrive\Documents\Projects\quan_li_thiet_bi"
```

### Bước 2: Tạo môi trường ảo Python 3.13 và cài thư viện
```bat
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### Bước 3: Tạo file `.env` từ file mẫu
* **Nếu dùng Command Prompt (`cmd`):**
  ```bat
  copy .env.example .env
  ```
* **Nếu dùng PowerShell:**
  ```powershell
  Copy-Item .env.example .env
  ```

### Bước 4: Khởi tạo Database (Migrate + Seed)
```bat
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.db.seed
```

> **Cách reset DB sạch từ đầu (hoặc khi gặp lỗi `table ... already exists`):**
> Tắt server (`Ctrl + C`), xóa các file `it_assets.db`, `it_assets.db-wal`, `it_assets.db-shm` (nếu có), rồi chạy lại `alembic upgrade head` và `app.db.seed`:
> * **PowerShell:**
>   ```powershell
>   Remove-Item -Force -ErrorAction SilentlyContinue it_assets.db, it_assets.db-wal, it_assets.db-shm
>   .\.venv\Scripts\python.exe -m alembic upgrade head
>   .\.venv\Scripts\python.exe -m app.db.seed
>   ```
> * **CMD:**
>   ```bat
>   del /f /q it_assets.db it_assets.db-wal it_assets.db-shm 2>nul
>   .\.venv\Scripts\python.exe -m alembic upgrade head
>   .\.venv\Scripts\python.exe -m app.db.seed
>   ```

### Bước 4b (tuỳ chọn): Dữ liệu demo phong phú cho frontend (`app.db.seed_demo`)
Dùng **thay cho** `app.db.seed` khi cần dữ liệu để demo giao diện. Tắt server trước khi chạy.
```bat
.\.venv\Scripts\python.exe -m app.db.seed_demo --reset
```
* Không có `--reset`: chỉ chạy khi DB còn trống (chưa có user nào); nếu DB đã có dữ liệu thì dừng với mã lỗi `2`.
* `--reset`: xóa `it_assets.db`, `-wal`, `-shm` và thư mục `storage/handovers/`, chạy `alembic upgrade head`, rồi seed.
* Luôn từ chối chạy khi `APP_ENV=production`.
* Mọi mốc thời gian đều **tính tương đối theo ngày chạy** (ví dụ "9 ngày trước"). Lịch sử được dựng bằng chính các service nghiệp vụ, chạy bên trong `override_utc_now(...)` (`app/core/database.py`) để "tua đồng hồ" về quá khứ. Nhờ vậy `audit_logs`, `auth_logs`, `notifications`, `stock_movements` và `assignments` đều sinh tự nhiên, không ghi đè thời gian sau khi đã ghi.
* Chạy lại với `--reset` cho cùng một bộ dữ liệu (random seed cố định `2026`); chỉ UUID và tên file lưu trữ là khác.

**Tài khoản demo:**

| Username | Mật khẩu | Vai trò | Ghi chú |
| :--- | :--- | :--- | :--- |
| `admin` | `Admin@123456` | ADMIN | Nguyễn Quản Trị - Phòng IT |
| `alice` | `User@123456` | USER | Nguyễn Thị An - Phát triển phần mềm |
| `bob` | `User@123456` | USER | Trần Văn Bình - Quản lý sản phẩm |
| `charlie` | `User@123456` | USER | Lê Minh Châu - Thiết kế UI/UX |
| `dung` | `User@123456` | USER | Phạm Tiến Dũng - Kế toán |
| `em.hoang` | `User@123456` | USER | Hoàng Thu Em - Nhân sự (username tối thiểu 3 ký tự) |
| `phuong` | `User@123456` | USER | Vũ Thanh Phương - Kinh doanh |
| `giang` | `User@123456` | USER | Đỗ Hà Giang - Marketing |
| `hung` | `User@123456` | USER | Bùi Quốc Hùng - Vận hành |
| `newbie` | `Newbie@123456` | USER | Mới tạo, **bắt buộc đổi mật khẩu** lần đầu |
| `tuan` | `User@123456` | USER | **Đã bị khóa**, không đăng nhập được |

**Nội dung dữ liệu (N = số ngày trước ngày chạy):**
* **Danh mục:** Laptop (Acer Nitro 5, Dell Latitude 5440, MacBook Air M2), Màn hình (Dell 24", LG 27"), Phụ kiện `CONSUMABLE` (Chuột, Bàn phím, Cáp HDMI).
* **30 thiết bị:** 14 `ASSIGNED`, 11 `IN_STOCK`, 2 `REPAIRING`, 1 `LOST`, 2 `RETIRED`, có vị trí (Kho tầng 1, Phòng IT, Tầng 3 - Khu A, ...). Vì `IN_STOCK` chỉ được chuyển sang `ASSIGNED`, các máy hỏng/mất/thanh lý đều đã được cấp cho người dùng trước khi đổi trạng thái.
* **Bảo hành:** 2 máy hết hạn trong 7 ngày, 3 máy trong 30 ngày, 3 máy trong 90 ngày, 1 máy đã hết hạn, còn lại > 1 năm. Job cảnh báo bảo hành được chạy ở cuối nên dashboard và thông báo có sẵn nội dung.
* **Truy vết `IT-ACER-01`:** Admin cấp cho `alice` (N=9) → `alice` bàn giao cho `bob` (N=7, ảnh PNG) → `bob` bàn giao cho `charlie` (N=4, PDF); cả hai biên bản đã được Admin xác nhận. Bước Admin cấp máy là assignment nên không có biên bản.
* **Bàn giao khác:** 1 TRANSFER `PENDING_CONFIRM` (`dung` → `em.hoang`, chờ quá 3 ngày); 1 TRANSFER `DISPUTED` (`phuong` → `giang`, đã hoàn tác về `phuong`); 1 LOAN sắp đến hạn (`hung` → `alice`, hạn sau 2 ngày); 1 LOAN quá hạn (`giang` → `bob`).
* **Kho vật tư:** Chuột còn 3 (dưới ngưỡng 5), Bàn phím 12, Cáp HDMI 40; có các dòng `IMPORT`, `EXPORT`, `FULFILL`, `RETURN` (`RETURN` sinh ra khi khóa `tuan` và thu hồi vật tư).
* **Yêu cầu:** 20 `PENDING` cùng xin chuột (8 người, demo tranh chấp 3 con / 20 yêu cầu), 1 `APPROVED`, 1 `PARTIALLY_FULFILLED` (xin 5, đã cấp 3), 1 `FULFILLED`, 1 `REJECTED` (có lý do), 1 `CLOSED`, 1 `CANCELLED`.
* **Log:** đăng nhập thành công, đăng nhập thất bại từ nhiều IP/username (có 1 đợt brute-force gây khóa tạm thời, đã hết hạn), đổi mật khẩu, khóa/mở khóa tài khoản.
* **Thông báo:** thông báo cũ đã được đánh dấu đọc. Admin còn thông báo chưa đọc về bảo hành, báo cáo bàn giao mới và yêu cầu mới; user còn thông báo chưa đọc về kết quả yêu cầu.

### Bước 5: Chạy Server
```bat
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
* API Base URL: `http://127.0.0.1:8000/api/v1`
* Swagger UI (OpenAPI): `http://127.0.0.1:8000/docs`
* Health Check: `http://127.0.0.1:8000/health`

### Bước 6: Chạy Test tự động (`pytest`)
* **Chạy toàn bộ (Unit + Concurrency + Kịch bản nghiệp vụ E2E):**
  ```bat
  .\.venv\Scripts\python.exe -m pytest -v
  ```
* **Chỉ chạy file kịch bản nghiệp vụ (`tests/e2e/test_kich_ban_nghiep_vu.py`, đối chiếu từ `kichbantest.txt`):**
  ```bat
  .\.venv\Scripts\python.exe -m pytest tests/e2e/test_kich_ban_nghiep_vu.py -v
  ```
* **Chạy riêng 1 test case bất kỳ (ví dụ `TC-ASN-01` hoặc nhóm `auth`):**
  ```bat
  .\.venv\Scripts\python.exe -m pytest tests/e2e/test_kich_ban_nghiep_vu.py -k "tc_asn_01" -v
  ```
* **Xem chi tiết log HTTP request/response trực tiếp trên terminal (thêm cờ `-s`):**
  ```bat
  .\.venv\Scripts\python.exe -m pytest tests/e2e/test_kich_ban_nghiep_vu.py -v -s
  ```
> **Lưu ý:**
> * Sau mỗi lần chạy `pytest`, hệ thống tự động xuất bảng báo cáo chi tiết ra file `tests/last_test_report.md`.
> * **Bảo vệ chống lệch (Drift Guardrails):**
>   1. [tests/migrations/](tests/migrations/test_closed_migration.py): gồm `test_upgrade_downgrade_upgrade` (seed đủ dữ liệu kể cả `CLOSED` → `downgrade` ánh xạ mất thông tin `CLOSED -> FULFILLED` → `upgrade head`), `test_check_matches_enum` (9 cột `CHECK` sinh từ Python `Enum` khớp `sqlite_master`), `test_schema_matches_models` (`compare_metadata` không sai lệch), và `test_critical_objects_exist` (partial unique indexes, trigger chặn `UPDATE`/`DELETE` `audit_logs`, `CHECK` tồn kho & `request_items`).
>   2. [tests/test_traceability.py](tests/test_traceability.py): `test_traceability_kichbantest_matches_pytest_markers` đối chiếu 1-1 mã `TC-*` trong [kichbantest.txt](kichbantest.txt) với decorator `@pytest.mark.tc(...)`.
>   3. [tests/architecture/](tests/architecture/test_returned_at_single_writer.py): `test_returned_at_single_writer_and_primitive_allowlist` kiểm tra chỉ `_close_assignment_row` được ghi `assignments.returned_at`, và chỉ 4 luồng nghiệp vụ trong allowlist được gọi nó (`close_active_assignment`, `create_handover`, `confirm_handover`, `return_consumable` — trong đó `return_consumable` đóng assignment vật tư tiêu hao, cộng lại `stock_items` và ghi `stock_movements` loại `RETURN` trong cùng transaction).
>   4. **Lưới bất biến trạng thái** ([tests/conftest.py](tests/conftest.py)): `assert_handover_assignment_invariants` kiểm tra sau các luồng bàn giao/concurrency: mọi báo cáo `PENDING_CONFIRM` có assignment đang mở của `to_user_id`; mỗi máy có tối đa 1 assignment đang mở; máy `IN_STOCK` có 0 và `ASSIGNED` có đúng 1 assignment đang mở.
> * **Chạy riêng kiểm tra schema & kiến trúc:**
>   ```bat
>   .\.venv\Scripts\python.exe -m pytest tests/migrations tests/architecture tests/test_traceability.py -v
>   ```
> * Bộ test chạy trên **file SQLite thật** (trong thư mục tạm `tmp_path`, chế độ `WAL` + `BEGIN IMMEDIATE`), không dùng `:memory:`, để kiểm chứng đúng hành vi lock đồng thời (20 threads tranh 1 thiết bị, 20 request tranh 3 chuột, optimistic locking, idempotency) và **không làm thay đổi dữ liệu trong `it_assets.db` của bạn**.

---

## 2. Môi trường VS Code

### Bước 1: Mở đúng thư mục dự án
Mở **File -> Open Folder...** và chọn đúng thư mục `quan_li_thiet_bi` (không mở thư mục cha `Projects`, để VS Code nhận diện đúng `.venv`, `pyproject.toml`, và `tests/`).

### Bước 2: Chọn Python Interpreter
1. Nhấn `Ctrl + Shift + P` -> gõ **`Python: Select Interpreter`**.
2. Chọn interpreter trong `.venv`:
   `.\.venv\Scripts\python.exe` (Python 3.13).

### Bước 3: Cấu hình Run & Debug (`F5`)
Tạo file `.vscode/launch.json` trong dự án với nội dung sau để chạy/debug FastAPI có breakpoint:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "FastAPI: Uvicorn (Debug)",
      "type": "debugpy",
      "request": "launch",
      "module": "uvicorn",
      "args": ["app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"],
      "jinja": true,
      "justMyCode": true,
      "envFile": "${workspaceFolder}/.env"
    }
  ]
}
```
Nhấn **`F5`** để khởi động server ở chế độ Debug (có thể đặt breakpoint trực tiếp trong `router.py`, `service.py`).

### Bước 4: Chạy Test trên giao diện VS Code (Test Explorer)
1. Mở biểu tượng **Testing** (hình bình tam giác ở thanh bên trái).
2. Nếu chưa cấu hình, bấm **Configure Python Tests** -> chọn **`pytest`** -> chọn thư mục **`tests`**.
3. Bạn có thể bấm nút **Run** / **Debug** từng test case trong `tests/unit/`, `tests/concurrency/` và `tests/e2e/test_kich_ban_nghiep_vu.py`.

### Bước 5: Extension gợi ý cho VS Code
* **Python** (`ms-python.python`) & **Python Debugger** (`ms-python.debugpy`)
* **SQLite Viewer** (`qwtel.sqlite-viewer`): mở trực tiếp file `it_assets.db` để kiểm tra dữ liệu bảng `users`, `devices`, `assignments`, `audit_logs`...

---

## 3. Môi trường Postman (Test thủ công)

### Bước 1: Import Collection và Environment
1. Mở Postman -> bấm **Import**.
2. Kéo/chọn 2 file trong thư mục `postman/`:
   * `postman/IT_Asset_Management.postman_collection.json`
   * `postman/IT_Asset_Local.postman_environment.json`
3. Ở góc trên bên phải Postman, đổi Environment từ *No Environment* sang **`IT Asset Management - Local`**.

### Bước 2: Lấy Token tự động
1. Đảm bảo server `uvicorn` đang chạy ở `http://127.0.0.1:8000`.
2. Mở folder **Auth -> Đăng nhập** -> bấm **Send**.
3. Script trong tab **Tests** sẽ tự động lưu `access_token` và `refresh_token` vào biến môi trường. Tất cả các request khác trong Collection đều đã cấu hình sẵn `Authorization: Bearer {{access_token}}`.

### Bước 3: Test các kịch bản mẫu có sẵn
* **Đổi mật khẩu lần đầu:** Dùng `Users -> Tạo mới Account` tạo user mới (mật khẩu mặc định `User@123456`), đăng nhập bằng user đó, gọi API nghiệp vụ sẽ bị `403 PASSWORD_CHANGE_REQUIRED` cho đến khi gọi `Auth -> Đổi Password (Lần đầu Đăng nhập / Reset)`.
* **Phân quyền RBAC (403):** Đăng nhập bằng `alice` (`USER`), chạy `Users -> User gọi API của Admin (Kỳ vọng 403)` -> trả về `403 FORBIDDEN`.
* **Lọc thiết bị chưa bàn giao:** Mở `Devices -> Danh sách Thiết bị`, vào tab **Params** tick chọn `unassigned_only = true`.
* **Bàn giao / Cho mượn A -> B kèm file (`multipart/form-data`):** Mở `Assignments & Handovers -> Tạo báo cáo bàn giao`, vào tab **Body -> form-data**, chọn `report_type` (`TRANSFER` hoặc `LOAN`), ở dòng `file` chọn ảnh `.jpg`/`.png` hoặc `.pdf`/`.docx` rồi bấm **Send**.
* **Chống bấm đúp (`Idempotency-Key`):** Gửi `Requests -> Tạo yêu cầu cấp phát (Có Idempotency-Key)` 2 lần liên tiếp cùng header `Idempotency-Key` -> nhận lại đúng 1 `request.id` duy nhất.

### Bước 4: Chạy hàng loạt bằng Collection Runner
* Bấm vào tên Collection **IT Asset Management API v1** -> chọn **Run** để chạy lần lượt các request.
* **Lưu ý quan trọng:** Postman Collection Runner gửi request **tuần tự** từng cái một, nên chỉ dùng để kiểm tra luồng chức năng. Để test **đua tải đồng thời thật sự** (nhiều thread bắn cùng mili-giây), hãy dùng `pytest` ở mục 1.

---

## 4. Biến môi trường (`.env`)

| Biến | Mặc định | Mô tả |
| :--- | :--- | :--- |
| `DATABASE_URL` | `sqlite:///./it_assets.db` | Connection string (đổi sang `postgresql+psycopg://...` khi nâng cấp) |
| `JWT_SECRET_KEY` | *(bắt buộc đổi ở prod)* | Secret ký JWT HS256 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Thời hạn access token |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Thời hạn refresh token |
| `DEFAULT_USER_PASSWORD` | `User@123456` | Mật khẩu mặc định cho tài khoản mới tạo |
| `CORS_ORIGINS` | `http://localhost:3000` | Danh sách origin Next.js (cách nhau dấu phẩy) |
| `STORAGE_LOCAL_DIR` | `./storage` | Thư mục lưu file đính kèm |
| `WARRANTY_ALERT_DAYS` | `90,30,7` | Các mốc ngày cảnh báo hết bảo hành |
| `HANDOVER_PENDING_ALERT_DAYS` | `3` | Số ngày chờ tối đa trước khi job nhắc Admin xử lý `PENDING_CONFIRM` |

---

## 5. Frontend (Next.js)

Frontend nằm trong thư mục [`frontend/`](frontend/README.md) (Next.js 16 + Ant Design 5 + TanStack Query). Chạy backend như trên, sau đó:

```powershell
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev
```

Mở `http://localhost:3000` (dùng `localhost` vì CORS chỉ cho phép origin này).

* **Lưu trữ Token (bản LAB):** token lưu trong `sessionStorage`, nên mỗi tab là một phiên độc lập (demo nhiều tài khoản cùng lúc). Đánh đổi bảo mật được ghi trong [`frontend/README.md`](frontend/README.md). Khi triển khai thật nên chuyển sang **BFF / Route Handlers** hoặc cookie **`httpOnly; Secure; SameSite`**.
* **Xử lý lỗi theo `error.code`:** mọi lỗi có dạng `{"success": false, "error": {"code": "...", "message": "..."}}`. Frontend ánh xạ toàn bộ mã lỗi trong một file duy nhất, `frontend/src/lib/errors.ts`.
* **Chỗ API còn thiếu cho frontend:** [`docs/backend-gaps.md`](docs/backend-gaps.md).

## 6. Backup SQLite & Triển khai Production (Docker + HTTPS)

* **Backup SQLite an toàn khi server đang chạy (WAL mode):**
  ```bat
  .\.venv\Scripts\python.exe scripts/backup_sqlite.py --dest ./backups --keep 14
  ```
* **Chạy bằng Docker Compose (kèm Caddy HTTPS reverse proxy):**
  ```bat
  docker compose up -d --build
  ```
  *(Cấu hình domain nội bộ trong `Caddyfile` để Caddy tự cấp phát chứng chỉ HTTPS; không chạy `app.db.seed` khi `APP_ENV=production` trừ khi đặt `ALLOW_PROD_SEED=true`.)*
