"use client";

import { useCallback, useState } from "react";

/**
 * Idempotency-Key cho các POST quan trọng (tạo yêu cầu, bàn giao, cấp phát).
 * Sinh MỘT lần khi mở form/dialog và dùng lại khi bấm gửi lại sau lỗi mạng,
 * nên backend không tạo bản ghi trùng. Gọi `renew()` mỗi lần mở form mới.
 */
export function useIdempotencyKey(): { key: string; renew: () => void } {
  const [key, setKey] = useState(() => crypto.randomUUID());
  const renew = useCallback(() => setKey(crypto.randomUUID()), []);
  return { key, renew };
}
