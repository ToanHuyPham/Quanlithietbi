// API client DUY NHẤT của ứng dụng.
// - Tự gắn header Authorization từ phiên của tab hiện tại.
// - Gặp 401 TOKEN_EXPIRED: gọi /auth/refresh MỘT LẦN (nhiều request cùng lúc chờ chung
//   một lần refresh = "single-flight"), rồi gửi lại request ban đầu.
// - Refresh thất bại hoặc 401 khác (bị khóa, token bị thu hồi...): xóa phiên -> về /login.
import createClient from "openapi-fetch";

import { ApiError, describeError, toApiError } from "@/lib/errors";
import { getSession, setSession } from "@/lib/session";
import type { components, paths } from "./schema";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

const LOGOUT_REASON_KEY = "it-assets.logout-reason";

/** Trang /login đọc lý do bị đăng xuất (nếu có) để hiển thị cho người dùng. */
export function peekLogoutReason(): string | null {
  return window.sessionStorage.getItem(LOGOUT_REASON_KEY);
}

export function clearLogoutReason(): void {
  window.sessionStorage.removeItem(LOGOUT_REASON_KEY);
}

export function forceLogout(reason: string | null): void {
  if (reason) window.sessionStorage.setItem(LOGOUT_REASON_KEY, reason);
  setSession(null); // RequireAuth thấy phiên rỗng sẽ chuyển về /login
}

// ---------------------------------------------------------------------------
// Refresh token (single-flight)
// ---------------------------------------------------------------------------
let refreshInFlight: Promise<boolean> | null = null;

async function refreshTokens(): Promise<boolean> {
  const session = getSession();
  if (!session) return false;
  try {
    const res = await fetch(`${API_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refreshToken }),
    });
    if (!res.ok) return false;
    const body = (await res.json()) as components["schemas"]["ApiResponse_TokenPairOut_"];
    setSession({ accessToken: body.data.access_token, refreshToken: body.data.refresh_token });
    return true;
  } catch {
    return false;
  }
}

function refreshOnce(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = refreshTokens().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

async function readErrorCode(res: Response): Promise<string | null> {
  try {
    const body: unknown = await res.clone().json();
    return toApiError(res.status, body).code;
  } catch {
    return null;
  }
}

function attachToken(req: Request): Request {
  const session = getSession();
  if (session) req.headers.set("Authorization", `Bearer ${session.accessToken}`);
  return req;
}

/** fetch có gắn token + tự refresh. Dùng cho mọi request tới backend. */
export async function authFetch(input: Request): Promise<Response> {
  const isLogin = input.url.endsWith("/auth/login");
  const retryCopy = input.clone(); // body chỉ đọc được 1 lần nên giữ bản sao để gửi lại
  const res = await fetch(attachToken(input));
  if (res.status !== 401 || isLogin || !getSession()) return res;

  const code = await readErrorCode(res);
  if (code === "TOKEN_EXPIRED") {
    const refreshed = await refreshOnce();
    if (refreshed) return fetch(attachToken(retryCopy));
    forceLogout("Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.");
    return res;
  }
  // TOKEN_REVOKED, ACCOUNT_INACTIVE, UNAUTHORIZED...: phiên không còn dùng được
  forceLogout(describeError(new ApiError(401, code ?? "UNAUTHORIZED", "")).message);
  return res;
}

/** Client có type sinh từ /openapi.json (npm run gen:api). */
export const api = createClient<paths>({ baseUrl: API_URL, fetch: authFetch });

// ---------------------------------------------------------------------------
// Bóc dữ liệu từ envelope { success, data, meta } hoặc ném ApiError
// ---------------------------------------------------------------------------
type Envelope<T> = { data: T; meta?: unknown };
type ClientResult<T> = { data?: Envelope<T>; error?: unknown; response: Response };

export type PageMeta = components["schemas"]["PaginationMeta"];
export type CursorMeta = components["schemas"]["CursorMeta"];

async function settle<T>(request: Promise<ClientResult<T>>): Promise<Envelope<T>> {
  let result: ClientResult<T>;
  try {
    result = await request;
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Network error");
  }
  if (result.data === undefined) throw toApiError(result.response.status, result.error);
  return result.data;
}

/** Trả về `data` của response thành công. */
export async function unwrap<T>(request: Promise<ClientResult<T>>): Promise<T> {
  return (await settle(request)).data;
}

function isPageMeta(meta: unknown): meta is PageMeta {
  return typeof meta === "object" && meta !== null && "total" in meta && "page" in meta;
}

function isCursorMeta(meta: unknown): meta is CursorMeta {
  return typeof meta === "object" && meta !== null && "has_more" in meta;
}

/** Danh sách phân trang theo trang (page/page_size). */
export async function unwrapPage<T>(request: Promise<ClientResult<T[]>>): Promise<{ items: T[]; meta: PageMeta }> {
  const envelope = await settle(request);
  const meta = isPageMeta(envelope.meta)
    ? envelope.meta
    : { page: 1, page_size: envelope.data.length, total: envelope.data.length, total_pages: 1 };
  return { items: envelope.data, meta };
}

/** Danh sách phân trang theo cursor (nhật ký). */
export async function unwrapCursor<T>(
  request: Promise<ClientResult<T[]>>,
): Promise<{ items: T[]; meta: CursorMeta }> {
  const envelope = await settle(request);
  const meta = isCursorMeta(envelope.meta) ? envelope.meta : { has_more: false, next_cursor: null, limit: 0 };
  return { items: envelope.data, meta };
}

/**
 * Gọi API "thô" (multipart upload, tải file blob) vẫn qua authFetch.
 * Ném ApiError nếu status không phải 2xx.
 */
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await authFetch(new Request(`${API_URL}${path}`, init));
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "Network error");
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      body = null;
    }
    throw toApiError(res.status, body);
  }
  return res;
}
