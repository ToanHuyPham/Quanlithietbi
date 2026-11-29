import { api, unwrap } from "@/api/client";
import { isAdminDevice, type DeviceAdmin } from "@/api/types";

/** GET /devices/{id} cho Admin (luôn trả DeviceAdminOut). */
export async function fetchAdminDevice(id: string): Promise<DeviceAdmin> {
  const device = await unwrap(api.GET("/api/v1/devices/{device_id}", { params: { path: { device_id: id } } }));
  if (!isAdminDevice(device)) throw new Error("Expected admin device payload");
  return device;
}

/** Assignment đang mở của một thiết bị (cần id để gọi API thu hồi). */
export async function fetchActiveAssignment(deviceId: string) {
  const list = await unwrap(
    api.GET("/api/v1/assignments", {
      params: { query: { device_id: deviceId, active_only: true, page: 1, page_size: 1 } },
    }),
  );
  return list[0] ?? null;
}
