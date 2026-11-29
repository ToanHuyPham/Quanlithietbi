// Phiên đăng nhập (access + refresh token) lưu trong sessionStorage.
// sessionStorage tách riêng theo TỪNG TAB => mỗi tab là một phiên độc lập
// (mở 3 tab, đăng nhập 3 tài khoản khác nhau được). Không dùng cookie.
//
// File này là một "external store" nhỏ: React đọc qua useSyncExternalStore
// (xem hook useSession) và tự vẽ lại khi phiên thay đổi.

export type Session = {
  accessToken: string;
  refreshToken: string;
};

const STORAGE_KEY = "it-assets.session";

let cached: Session | null | undefined; // undefined = chưa đọc từ sessionStorage
const listeners = new Set<() => void>();

function isSession(value: unknown): value is Session {
  return (
    typeof value === "object" &&
    value !== null &&
    "accessToken" in value &&
    "refreshToken" in value &&
    typeof value.accessToken === "string" &&
    typeof value.refreshToken === "string"
  );
}

function readFromStorage(): Session | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return isSession(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

/** Phiên hiện tại của tab này (null nếu chưa đăng nhập hoặc đang chạy trên server). */
export function getSession(): Session | null {
  if (typeof window === "undefined") return null;
  if (cached === undefined) cached = readFromStorage();
  return cached;
}

export function setSession(session: Session | null): void {
  cached = session;
  if (session) {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  } else {
    window.sessionStorage.removeItem(STORAGE_KEY);
  }
  listeners.forEach((listener) => listener());
}

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
