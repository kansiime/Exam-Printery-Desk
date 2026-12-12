// Talks to the Django API on the same site. Django's session cookie keeps people
// signed in; every change sends the CSRF token Django gave us.

export class ApiError extends Error {
  status: number;
  fields: Record<string, string>;
  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message);
    this.status = status;
    this.fields = fields;
  }
}

export class OfflineError extends Error {}

// The super admin chooses which branch to work in (empty = all branches). Everyone else always
// works in their own branch: the server ignores this for them.
const BRANCH_KEY = "printery-branch";
export function getBranch(): string {
  try { return localStorage.getItem(BRANCH_KEY) ?? ""; } catch { return ""; }
}
export function setBranch(id: string) {
  try { id ? localStorage.setItem(BRANCH_KEY, id) : localStorage.removeItem(BRANCH_KEY); } catch {}
}
/** Headers for a plain fetch (downloads) that must stay in the chosen branch. */
export const branchHeaders = (): Record<string, string> => (getBranch() ? { "X-Branch": getBranch() } : {});

/** Download a file (e.g. an Excel report) from the API and save it under the server's file name. */
export async function download(path: string, fallbackName: string) {
  const [route, query] = path.split("?");
  const url = "/api/" + route.replace(/^\/+|\/+$/g, "") + "/" + (query ? "?" + query : "");
  const res = await fetch(url, { credentials: "same-origin", headers: branchHeaders() });
  if (!res.ok) throw new ApiError(res.status, "Could not download the file. Try again.");
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}

function cookie(name: string) {
  return document.cookie.split("; ").find((c) => c.startsWith(name + "="))?.split("=")[1] ?? "";
}

function messageFrom(data: unknown): [string, Record<string, string>] {
  if (!data || typeof data !== "object") return ["Something went wrong. Try again.", {}];
  const fields: Record<string, string> = {};
  let first = "";
  for (const [k, v] of Object.entries(data as Record<string, unknown>)) {
    const text = Array.isArray(v) ? String(v[0]) : typeof v === "string" ? v : "";
    if (!text) continue;
    fields[k] = text;
    if (!first) first = text;
  }
  return [first || "Something went wrong. Try again.", fields];
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData; passive?: boolean } = {}): Promise<T> {
  const method = opts.method ?? (opts.body || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = { Accept: "application/json", ...branchHeaders() };
  // Background checks (alerts, session time left) don't count as the person being active.
  if (opts.passive) headers["X-Activity"] = "passive";
  if (method !== "GET") {
    if (!cookie("csrftoken")) await fetch("/api/auth/csrf/", { credentials: "same-origin" }).catch(() => undefined);
    headers["X-CSRFToken"] = decodeURIComponent(cookie("csrftoken"));
  }
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  const [route, query] = path.split("?");
  const url = "/api/" + route.replace(/^\/+|\/+$/g, "") + "/" + (query ? "?" + query : "");
  // A sleeping or restarting server answers 502/503/504 for up to a minute. Reading data and
  // signing in are safe to repeat, so wait and try again; saving a record is not retried
  // (it could be saved twice), the person is asked to try again instead.
  const safeToRepeat = method === "GET" || route.replace(/\/+$/, "") === "auth/login";
  for (let attempt = 0; ; attempt++) {
    try {
      res = await fetch(url, { method, headers, body, credentials: "same-origin" });
    } catch {
      throw new OfflineError("No connection. Check your network and try again.");
    }
    if (![502, 503, 504].includes(res.status) || !safeToRepeat || attempt >= 5) break;
    if (attempt === 0) window.dispatchEvent(new CustomEvent("printery:waking"));
    await new Promise((r) => setTimeout(r, 4000 + attempt * 4000));
  }
  window.dispatchEvent(new CustomEvent("printery:awake"));
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && data?.code === "session_ended") {
      // The session timed out or was signed out elsewhere: the frame sends the person to sign in again.
      // Kept here too, so the sign-in page can say why even when this was the very first request after a reload.
      try {
        if (!sessionStorage.getItem("printery-session-ended") && location.pathname !== "/login")
          sessionStorage.setItem("printery-session-ended", JSON.stringify({ message: data.detail, next: location.pathname }));
        const c = new BroadcastChannel("printery-session"); c.postMessage({ type: "ended", message: data.detail }); c.close();
      } catch {}
      window.dispatchEvent(new CustomEvent("printery:session-ended", { detail: data.detail }));
      throw new ApiError(401, data.detail);
    }
    if (res.status === 403 && data?.detail?.includes("CSRF")) throw new ApiError(403, "Your session expired. Reload the page.");
    let [msg, fields] = messageFrom(data);
    // Not a normal answer from the backend: show the code so the cause can be found.
    if (!data || typeof data !== "object") msg = [502, 503, 504].includes(res.status)
      ? "The server is starting up or restarting. Wait a minute and try again. Nothing was saved."
      : `The app could not reach the server (error ${res.status}). Try again in a minute; if it keeps happening, tell the owner.`;
    throw new ApiError(res.status, res.status === 401 || res.status === 403 && !data ? "Please sign in again." : msg, fields);
  }
  return data as T;
}

export function toForm(values: Record<string, unknown>) {
  const f = new FormData();
  for (const [k, v] of Object.entries(values)) {
    if (v === undefined || v === null || v === "") continue;
    // Photos need a file name with an extension or Django refuses them.
    if (v instanceof Blob) f.append(k, v, v instanceof File && v.name ? v.name : `${k}.jpg`);
    else f.append(k, String(v));
  }
  return f;
}
