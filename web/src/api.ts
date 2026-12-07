export type Row = Record<string, any>;
export type State = {
  return_inbox?: Row[];
  user: Row;
  products: Row[];
  orders: Row[];
  shipments: Row[];
  suppliers: Row[];
  accounts: Row[];
  expenses: Row[];
  users: Row[];
  settings: Row;
  integrations: Row[];
  report: Row;
  mock_enabled: boolean;
  pending_payout_minor: number;
};
let token = sessionStorage.getItem("selcheck-session") || "";
const pending = new Map<string, string>();
export async function api(path: string, options: RequestInit = {}) {
  const response = await fetch("/api" + path, {
    ...options,
    headers: {
      ...(!(options.body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
      Authorization: "Bearer " + token,
      ...options.headers,
    },
  });
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: "Сервер недоступен" }));
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Проверьте заполнение полей",
    );
  }
  return response.json();
}
export async function readProductPhoto(id: number, version: string, signal: AbortSignal) {
  const response = await fetch(`/api/products/${id}/photo?version=${encodeURIComponent(version)}`, {
    headers: {Authorization:"Bearer " + token}, signal,
  });
  if (!response.ok) throw new Error("Не удалось загрузить фото товара");
  return response.blob();
}
export async function login() {
  const tg = (window as any).Telegram?.WebApp;
  tg?.ready();
  tg?.expand();
  tg?.setHeaderColor?.("#101418");
  tg?.setBackgroundColor?.("#101418");
  if (token) {
    const response = await fetch("/api/auth/session", {
      headers: { Authorization: "Bearer " + token },
    });
    if (response.ok) return;
    if (response.status !== 401) throw new Error("Не удалось проверить сессию. Повторите попытку");
    token = "";
    sessionStorage.removeItem("selcheck-session");
  }
  if (tg?.initData) {
    const x = await api("/auth/telegram", {
      method: "POST",
      body: JSON.stringify({ init_data: tg.initData }),
    });
    token = x.token;
    sessionStorage.setItem("selcheck-session", token);
    return;
  }
  if (!token)
    throw new Error(
      "Откройте SelCheck через кнопку приложения в Telegram-боте. Доступ разрешен только Максу и Нурику.",
    );
}
export async function command(action: string, payload: Row) {
  const fingerprint = JSON.stringify({ action, payload });
  const key = pending.get(fingerprint) || crypto.randomUUID();
  pending.set(fingerprint, key);
  const result = await api("/commands", {
    method: "POST",
    body: JSON.stringify({ key, action, payload }),
  });
  pending.delete(fingerprint);
  return result;
}
export async function downloadDocument(id: number, filename = "selcheck-document", collection = "documents") {
  const res = await fetch("/api/" + collection + "/" + id, {
    headers: { Authorization: "Bearer " + token },
  });
  if (!res.ok) throw new Error("Не удалось открыть документ");
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
export const rub = (minor: number | string | null | undefined) =>
  new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency: "RUB",
    maximumFractionDigits: 2,
  }).format(Number(minor || 0) / 100);
export const date = (s: string) =>
  new Date(s).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
export const today = () =>
  new Date(Date.now() - new Date().getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
export const iso = (s: string) => new Date(s).toISOString();
export const statuses: Row = {
  RESERVED: "К отправке",
  DELIVERY: "В пути",
  BOUGHT: "Выкуплен",
  CANCELLED: "Отменен",
  RETURNED: "Возвращен",
};
export const locations: Row = {
  OWN_WAREHOUSE: "Собственный склад",
  RESERVED: "Резерв",
  CUSTOMER_DELIVERY: "В доставке",
  MARKETPLACE_WAREHOUSE: "Склад МП",
  CHINA_IN_TRANSIT: "Из Китая",
  DEFECTIVE: "Брак",
  available: "Доступно",
};

export type Attachment = { file: File; title: string };
export async function documentBlob(id: number, signal?: AbortSignal) {
  const response = await fetch(`/api/shipment-documents/${id}`, { headers: { Authorization: "Bearer " + token }, signal });
  if (!response.ok) throw new Error("Не удалось загрузить документ");
  return response.blob();
}
