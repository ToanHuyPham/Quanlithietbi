// Hiển thị thời gian theo giờ Việt Nam. Backend lưu và trả về UTC (ISO-8601).
import dayjs from "dayjs";
import timezone from "dayjs/plugin/timezone";
import utc from "dayjs/plugin/utc";
import "dayjs/locale/vi";

dayjs.extend(utc);
dayjs.extend(timezone);
dayjs.locale("vi");

export const VN_TZ = "Asia/Ho_Chi_Minh";

/** dd/MM/yyyy HH:mm (giờ Việt Nam). */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return dayjs.utc(value).tz(VN_TZ).format("DD/MM/YYYY HH:mm");
}

/** dd/MM/yyyy (giờ Việt Nam). */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return dayjs.utc(value).tz(VN_TZ).format("DD/MM/YYYY");
}

export function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${new Intl.NumberFormat("vi-VN").format(value)} ₫`;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** Số ngày còn lại tới một mốc (âm nếu đã qua). `now` truyền từ ngoài để component thuần (pure). */
export function daysUntil(value: string, now: number): number {
  return Math.floor((dayjs.utc(value).valueOf() - now) / 86_400_000);
}
