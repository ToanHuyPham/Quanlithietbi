"use client";

import { useState } from "react";

/** Thời điểm hiện tại (ms), cố định trong vòng đời component -> render vẫn "thuần". */
export function useNow(): number {
  const [now] = useState(() => Date.now());
  return now;
}
