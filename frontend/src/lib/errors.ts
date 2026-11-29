// FILE DUY NHẤT ánh xạ mã lỗi backend (error.code) -> thông báo tiếng Việt + hành động.
// Backend luôn trả lỗi dạng: { success: false, error: { code, message, details } }.
// Hook useApiError (src/hooks/useApiError.ts) đọc bảng này để thực hiện hành động.

/** Hành động frontend làm sau khi báo lỗi. */
export type ErrorAction =
  | "none" // chỉ hiện thông báo
  | "refetch" // dữ liệu trên màn hình đã cũ -> tải lại
  | "conflict-dialog" // mở hộp thoại "Dữ liệu đã bị người khác cập nhật" + nút tải lại
  | "form" // gắn lỗi vào từng ô nhập (422)
  | "go-login" // phiên không còn hợp lệ -> về /login
  | "go-change-password"; // bắt buộc đổi mật khẩu

type ErrorRule = { message: string; action: ErrorAction };

export const ERROR_RULES: Record<string, ErrorRule> = {
  // Xác thực / phiên
  INVALID_CREDENTIALS: { message: "Sai tên đăng nhập hoặc mật khẩu.", action: "none" },
  PASSWORD_CHANGE_REQUIRED: { message: "Bạn cần đổi mật khẩu trước khi tiếp tục.", action: "go-change-password" },
  TOKEN_EXPIRED: { message: "Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.", action: "go-login" },
  TOKEN_REVOKED: { message: "Phiên đăng nhập đã bị thu hồi (mật khẩu hoặc quyền vừa thay đổi).", action: "go-login" },
  UNAUTHORIZED: { message: "Bạn cần đăng nhập để tiếp tục.", action: "go-login" },
  ACCOUNT_INACTIVE: { message: "Tài khoản đã bị khóa. Liên hệ Admin.", action: "go-login" },
  ACCOUNT_LOCKED: { message: "Tài khoản đang bị khóa tạm thời. Vui lòng thử lại sau.", action: "none" },
  RATE_LIMITED: { message: "Bạn thử quá nhiều lần. Vui lòng đợi rồi thử lại.", action: "none" },
  FORBIDDEN: { message: "Bạn không có quyền thực hiện thao tác này.", action: "none" },

  // Dữ liệu / tranh chấp
  NOT_FOUND: { message: "Không tìm thấy dữ liệu (có thể vừa bị xóa).", action: "refetch" },
  CONFLICT: { message: "Thao tác xung đột với dữ liệu hiện tại.", action: "refetch" },
  DEVICE_ALREADY_ASSIGNED: { message: "Thiết bị vừa được cấp cho người khác.", action: "refetch" },
  HANDOVER_PENDING_CONFIRM: {
    message: "Thiết bị đang có biên bản bàn giao chờ Admin xác nhận, chưa thể bàn giao tiếp.",
    action: "refetch",
  },
  HANDOVER_ALREADY_PROCESSED: { message: "Biên bản này đã được Admin khác xử lý trước.", action: "refetch" },
  INVALID_STATE_TRANSITION: { message: "Trạng thái vừa thay đổi, không thể thực hiện thao tác này.", action: "refetch" },
  OUT_OF_STOCK: { message: "Kho không còn đủ số lượng.", action: "refetch" },
  OPTIMISTIC_LOCK_CONFLICT: { message: "Dữ liệu đã bị người khác cập nhật.", action: "conflict-dialog" },
  IDEMPOTENCY_CONFLICT: { message: "Yêu cầu trùng với một thao tác trước đó nhưng khác nội dung.", action: "none" },

  // Tệp tải lên
  PAYLOAD_TOO_LARGE: { message: "Tệp quá lớn (tối đa 10 MB).", action: "none" },
  UNSUPPORTED_MEDIA_TYPE: { message: "Định dạng tệp không được hỗ trợ (chỉ JPG, PNG, PDF, DOC, DOCX).", action: "none" },

  // 422
  VALIDATION_ERROR: { message: "Dữ liệu nhập chưa hợp lệ, vui lòng kiểm tra các ô được đánh dấu.", action: "form" },

  // Hệ thống
  INTERNAL_ERROR: { message: "Máy chủ gặp lỗi. Vui lòng thử lại.", action: "none" },
  NETWORK_ERROR: { message: "Không kết nối được máy chủ. Kiểm tra backend đã chạy chưa.", action: "none" },
};

const FALLBACK_RULE: ErrorRule = { message: "Đã có lỗi xảy ra.", action: "none" };

/** Lỗi gọi API đã chuẩn hóa. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Dựng ApiError từ HTTP status + body JSON (body có thể không đúng định dạng). */
export function toApiError(status: number, body: unknown): ApiError {
  if (isRecord(body) && isRecord(body.error)) {
    const { code, message, details } = body.error;
    return new ApiError(
      status,
      typeof code === "string" ? code : "UNKNOWN",
      typeof message === "string" ? message : "",
      details ?? null,
    );
  }
  return new ApiError(status, status >= 500 ? "INTERNAL_ERROR" : "UNKNOWN", "");
}

/** Lấy rule (thông báo + hành động) cho một lỗi bất kỳ. */
export function describeError(error: unknown): ErrorRule & { code: string } {
  if (error instanceof ApiError) {
    const rule = ERROR_RULES[error.code] ?? FALLBACK_RULE;
    return { ...rule, code: error.code };
  }
  return { ...FALLBACK_RULE, code: "UNKNOWN" };
}

/** Số giây phải chờ khi bị 429 (backend gửi trong error.details.retry_after_seconds). */
export function retryAfterSeconds(error: unknown): number | null {
  if (error instanceof ApiError && error.code === "RATE_LIMITED" && isRecord(error.details)) {
    const value = error.details.retry_after_seconds;
    if (typeof value === "number" && value > 0) return Math.ceil(value);
  }
  return null;
}

export type FieldError = { name: (string | number)[]; errors: string[] };

/**
 * Chuyển lỗi 422 của FastAPI (details = [{ loc: ["body", "username"], msg }])
 * thành danh sách lỗi theo ô nhập cho Ant Design Form.setFields().
 */
export function validationFieldErrors(error: unknown): FieldError[] {
  if (!(error instanceof ApiError) || error.code !== "VALIDATION_ERROR" || !Array.isArray(error.details)) {
    return [];
  }
  const result: FieldError[] = [];
  for (const item of error.details) {
    if (!isRecord(item) || !Array.isArray(item.loc)) continue;
    const loc = item.loc.filter((part): part is string | number => typeof part === "string" || typeof part === "number");
    if (loc[0] !== "body" || loc.length < 2) continue; // chỉ gắn lỗi của body vào form
    result.push({ name: loc.slice(1), errors: [translateValidationMessage(item)] });
  }
  return result;
}

function translateValidationMessage(item: Record<string, unknown>): string {
  const type = typeof item.type === "string" ? item.type : "";
  const ctx = isRecord(item.ctx) ? item.ctx : {};
  switch (type) {
    case "missing":
      return "Trường này là bắt buộc";
    case "string_too_short":
      return `Tối thiểu ${String(ctx.min_length ?? "")} ký tự`;
    case "string_too_long":
      return `Tối đa ${String(ctx.max_length ?? "")} ký tự`;
    case "string_pattern_mismatch":
      return "Chỉ dùng chữ không dấu, số và các ký tự . _ -";
    case "value_error":
      return typeof item.msg === "string" && item.msg.includes("email") ? "Email không hợp lệ" : "Giá trị không hợp lệ";
    case "greater_than_equal":
      return `Giá trị phải ≥ ${String(ctx.ge ?? "")}`;
    case "less_than_equal":
      return `Giá trị phải ≤ ${String(ctx.le ?? "")}`;
    default:
      return typeof item.msg === "string" ? item.msg : "Giá trị không hợp lệ";
  }
}
