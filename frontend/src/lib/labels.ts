// Nhãn tiếng Việt + màu cho các trạng thái/enum của backend.

type Label = { text: string; color: string };

export const DEVICE_STATUS: Record<string, Label> = {
  IN_STOCK: { text: "Trong kho", color: "green" },
  ASSIGNED: { text: "Đang sử dụng", color: "blue" },
  REPAIRING: { text: "Đang sửa chữa", color: "orange" },
  LOST: { text: "Thất lạc", color: "red" },
  RETIRED: { text: "Thanh lý", color: "default" },
};

/**
 * Chuyển trạng thái hợp lệ qua PATCH /devices/{id}/status (giống ALLOWED_DEVICE_TRANSITIONS
 * ở backend). IN_STOCK -> ASSIGNED không nằm ở đây vì phải đi qua "Cấp phát".
 */
export const DEVICE_STATUS_TRANSITIONS: Record<string, string[]> = {
  IN_STOCK: [],
  ASSIGNED: ["IN_STOCK", "REPAIRING", "LOST", "RETIRED"],
  REPAIRING: ["IN_STOCK", "RETIRED"],
  LOST: [],
  RETIRED: [],
};

export const REQUEST_STATUS: Record<string, Label> = {
  PENDING: { text: "Chờ duyệt", color: "gold" },
  APPROVED: { text: "Đã duyệt", color: "blue" },
  PARTIALLY_FULFILLED: { text: "Cấp một phần", color: "cyan" },
  FULFILLED: { text: "Đã cấp đủ", color: "green" },
  REJECTED: { text: "Từ chối", color: "red" },
  CLOSED: { text: "Đã đóng", color: "default" },
  CANCELLED: { text: "Đã hủy", color: "default" },
};

export const HANDOVER_STATUS: Record<string, Label> = {
  PENDING_CONFIRM: { text: "Chờ xác nhận", color: "gold" },
  CONFIRMED: { text: "Đã xác nhận", color: "green" },
  DISPUTED: { text: "Bị từ chối", color: "red" },
};

export const HANDOVER_TYPE: Record<string, Label> = {
  TRANSFER: { text: "Bàn giao", color: "purple" },
  LOAN: { text: "Cho mượn", color: "geekblue" },
};

export const MOVEMENT_TYPE: Record<string, Label> = {
  IMPORT: { text: "Nhập kho", color: "green" },
  EXPORT: { text: "Xuất kho", color: "orange" },
  ADJUST: { text: "Điều chỉnh", color: "default" },
  FULFILL: { text: "Cấp phát", color: "blue" },
  RETURN: { text: "Thu hồi", color: "cyan" },
};

export const AUTH_EVENT: Record<string, Label> = {
  LOGIN_SUCCESS: { text: "Đăng nhập", color: "green" },
  LOGIN_FAILED: { text: "Đăng nhập thất bại", color: "red" },
  PASSWORD_CHANGED: { text: "Đổi mật khẩu", color: "blue" },
  PASSWORD_RESET: { text: "Reset mật khẩu", color: "purple" },
  ACCOUNT_LOCKED: { text: "Khóa tài khoản", color: "volcano" },
  ACCOUNT_UNLOCKED: { text: "Mở khóa", color: "cyan" },
};

export const ROLE: Record<string, Label> = {
  ADMIN: { text: "Admin", color: "magenta" },
  USER: { text: "Nhân viên", color: "blue" },
};

export function labelOf(map: Record<string, Label>, key: string): Label {
  return map[key] ?? { text: key, color: "default" };
}
