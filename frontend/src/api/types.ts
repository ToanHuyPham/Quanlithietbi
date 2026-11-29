// Tên ngắn gọn cho các kiểu dữ liệu sinh từ OpenAPI (src/api/schema.d.ts).
import type { components } from "./schema";

type S = components["schemas"];

export type Me = S["AuthMeOut"];
export type UserItem = S["UserOut"];
export type UserDirectoryItem = S["UserDirectoryOut"];
export type DeviceAdmin = S["DeviceAdminOut"];
export type DeviceUser = S["DeviceUserOut"];
export type DeviceModel = S["DeviceModelOut"];
export type Category = S["CategoryOut"];
export type Assignment = S["AssignmentOut"];
export type Handover = S["HandoverReportOut"];
export type Attachment = S["AttachmentOut"];
export type RequestItem = S["RequestOut"];
export type BacklogItem = S["BacklogItemOut"];
export type StockMovement = S["StockMovementOut"];
export type AuditLog = S["AuditLogOut"];
export type AuthLog = S["AuthLogOut"];
export type NotificationItem = S["NotificationOut"];
export type DashboardSummary = S["DashboardSummaryOut"];

/** GET /devices trả DeviceAdminOut (Admin) hoặc DeviceUserOut (User): phân biệt bằng field `version`. */
export function isAdminDevice(device: DeviceAdmin | DeviceUser): device is DeviceAdmin {
  return "version" in device;
}
