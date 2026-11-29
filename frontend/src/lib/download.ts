// Tải/xem tệp đính kèm. Không dùng <a href> trực tiếp vì thẻ <a> không gửi được
// header Authorization -> gọi fetch có token, nhận blob rồi mới mở/tải.
import { apiFetch } from "@/api/client";

export async function openAttachment(
  attachment: { id: string; original_filename: string },
  mode: "view" | "download",
): Promise<void> {
  const res = await apiFetch(`/api/v1/attachments/${attachment.id}/download`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  if (mode === "view") {
    window.open(url, "_blank", "noopener");
  } else {
    const link = document.createElement("a");
    link.href = url;
    link.download = attachment.original_filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  }
  // Giữ URL một lúc để tab mới kịp đọc rồi giải phóng bộ nhớ
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
