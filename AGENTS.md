# AGENTS.md

Hướng dẫn cho AI agent (Claude Code, Codex, ...) làm việc trong repo này.
`CLAUDE.md` chỉ trỏ sang file này — mọi quy tắc chỉ viết ở đây, không viết hai bản.

## Tổng quan

- **Backend** (đã chốt): FastAPI + SQLite + SQLAlchemy 2.x + Alembic, Python >= 3.13, venv tại `.venv`.
  Mã nguồn trong `app/`, `alembic/`, `scripts/`, `tests/`. API dưới tiền tố `/api/v1`.
- **Frontend** (đang xây dựng): thư mục `frontend/` — React + TypeScript + Ant Design.

## Quy tắc bắt buộc

### 1. Không sửa backend

Không chỉnh, thêm, xóa bất kỳ file nào của backend: `app/`, `alembic/`, `scripts/`, `tests/`,
`pyproject.toml`, `alembic.ini`, `Dockerfile`, `docker-compose.yml`, `Caddyfile`.
Chỉ được **đọc** backend để biết endpoint, schema request/response và quy tắc phân quyền.

### 2. Thiếu API thì ghi vào `docs/backend-gaps.md`

Khi frontend cần một endpoint, field, bộ lọc hay hành vi mà backend chưa có:

- Không tự thêm vào backend, không giả lập ngầm bằng dữ liệu cứng mà không ghi chú.
- Ghi một mục vào `docs/backend-gaps.md` (tạo file nếu chưa có), rồi làm tiếp phần làm được.

Mẫu mỗi mục:

```markdown
## <Tên ngắn của nhu cầu>
- Màn hình / tính năng: <trang hoặc component cần>
- Cần: <method + path, hoặc field / tham số còn thiếu>
- Hiện trạng backend: <endpoint gần nhất đang có, file tham chiếu trong app/>
- Tạm thời ở frontend: <ẩn nút, hiển thị thông báo, ... hoặc "chưa làm">
```

### 3. TypeScript không dùng `any`

- Cấm `any` dưới mọi dạng: `: any`, `as any`, `any[]`, `Record<string, any>`, generic mặc định ra `any`.
- Dữ liệu chưa rõ kiểu dùng `unknown` rồi thu hẹp kiểu (type guard).
- Định nghĩa type cho request/response bám theo schema Pydantic của backend (`app/modules/*/schemas.py`).

### 4. Giao diện dùng Ant Design

- Dùng component của Ant Design (`antd`, `@ant-design/icons`) cho layout, form, bảng, modal, thông báo.
- Không thêm thư viện UI khác (MUI, Bootstrap, Chakra, ...).

### 5. Phiên đăng nhập theo từng tab

- Mỗi tab trình duyệt là một phiên riêng: lưu access token và refresh token trong `sessionStorage`,
  **không** dùng `localStorage` hay cookie dùng chung giữa các tab.
- Đăng nhập hoặc đăng xuất ở tab này không làm thay đổi phiên của tab khác
  (không đồng bộ phiên qua sự kiện `storage` / `BroadcastChannel`).
- Backend xác thực bằng header `Authorization: Bearer <access_token>`; access token hết hạn sau 15 phút,
  dùng refresh token (7 ngày) để lấy token mới.

### 6. Kiểm tra sau mỗi thay đổi

Sau mỗi thay đổi ở frontend, chạy trong `frontend/`:

```sh
npm run lint && npm run build
```

(Windows PowerShell 5.1 không có `&&`: dùng `npm run lint; if ($?) { npm run build }`.)

Chỉ coi là xong khi cả hai lệnh pass, không còn lỗi lint hay lỗi type.

## Chạy backend để phát triển frontend

```sh
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m app.db.seed
.venv/Scripts/python.exe -m uvicorn app.main:app --reload
```

- API: `http://127.0.0.1:8000/api/v1`, tài liệu OpenAPI: `http://127.0.0.1:8000/docs`.
- CORS mặc định chỉ cho phép `http://localhost:3000` → chạy dev server frontend ở cổng 3000.
