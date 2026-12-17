import type { Attachment } from "./api";
import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Home as HomeIcon,
  ChartNoAxesCombined,
  Plus,
  Package,
  Wallet,
  ArrowLeft,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
  Truck,
  Receipt,
  Ruler,
  Settings,
} from "lucide-react";
import { State, Row, api, command, login, iso } from "./api";
import { Modal, Tabs } from "./ui";
import { Forms, titles } from "./forms";
import * as Views from "./views";
import "./style.css";
import {PrintLabelsPage} from "./labels";
function App() {
  const [data, setData] = useState<State>();
  const [view, setView] = useState("home");
  const [id, setId] = useState<number>();
  const history = useRef<{view:string;id?:number}[]>([]);
  const currentRoute = useRef<{view:string;id?:number}>({view:"home"});
  const [modal, setModal] = useState<{ kind: string; item?: Row }>();
  const [quick, setQuick] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [period, setPeriod] = useState("month");
  const [from, setFrom] = useState(
    new Date(Date.now() - 29 * 86400000).toLocaleDateString("sv-SE"),
  );
  const [to, setTo] = useState(new Date().toLocaleDateString("sv-SE"));
  const [ready, setReady] = useState(false);
  const requestSeq = useRef(0);
  function range():Record<string,string> {
    return period === 'custom' ? {period,start_day:from,end_day:to} : {period};
  }
  async function refresh() {
    const seq = ++requestSeq.current;
    const r = range();
    const state = await api("/state?" + new URLSearchParams(r));
    if (seq === requestSeq.current) setData(state);
  }
  useEffect(() => {
    login()
      .then(() => setReady(true))
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (ready) refresh().catch((e) => setError(e.message));
  }, [ready, period, from, to]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 4000);
    return () => clearTimeout(t);
  }, [toast]);
  useEffect(() => {
    const tg = (window as any).Telegram?.WebApp;
    if (view !== "home" || modal || quick) {
      tg?.BackButton?.show();
      tg?.BackButton?.onClick(back);
    } else tg?.BackButton?.hide();
    return () => tg?.BackButton?.offClick(back);
  }, [view, id, modal, quick]);
  function back() {
    const dialogs = document.querySelectorAll<HTMLDialogElement>("dialog[open]");
    const topDialog = dialogs[dialogs.length - 1];
    if (topDialog) {
      const event = new Event("cancel", {cancelable:true});
      if (topDialog.dispatchEvent(event)) topDialog.close();
      return;
    }
    if (modal) {setModal(undefined);return;}
    if (quick) {setQuick(false);return;}
    const previous = history.current.pop() ?? {view:"home"};
    currentRoute.current = previous;
    setView(previous.view);
    setId(previous.id);
    setError("");
    window.scrollTo({top:0});
  }
  function go(v: string, newId?: number) {
    if (currentRoute.current.view === v && currentRoute.current.id === newId) return;
    history.current.push(currentRoute.current);
    currentRoute.current = {view:v,id:newId};
    setView(v);
    setId(newId);
    setError("");
    window.scrollTo({ top: 0 });
  }
  function open(kind: string, item?: Row) {
    setQuick(false);
    setError("");
    setModal({ kind, item });
  }
  async function save(action: string, payload: Row, file?: File | Attachment[]) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await command(action, payload);
      setModal(undefined);
      const failed: string[] = [];
      for (const attachment of (Array.isArray(file) ? file : file ? [file] : [])) {
        const fd = new FormData();
        const selected = attachment instanceof File ? { file: attachment, title: "" } : attachment;
        fd.append("file", selected.file);
        fd.append("title", selected.title);
        try {
          const collection = action === "shipment.create" ? "shipments" : "expenses";
          await api(`/${collection}/${result.id}/document`, { method: "POST", body: fd });
        } catch (e) {
          failed.push(selected.file.name + ": " + (e as Error).message);
        }
      }
      if (failed.length) setError("Запись сохранена. Не удалось прикрепить: " + failed.join("; ") + ". Добавьте документы в карточке записи.");
      await refresh();
      setToast("Сохранено");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function act(action: string, payload: Row, confirmation?: string) {
    if (confirmation && !window.confirm(confirmation)) return;
    await save(action, payload);
  }
  const nav = [
    { id: "home", label: "Главная", icon: HomeIcon },
    { id: "sales", label: "Продажи", icon: ChartNoAxesCombined },
    { id: "add", label: "Добавить", icon: Plus },
    { id: "products", label: "Товары", icon: Package },
    { id: "finances", label: "Финансы", icon: Wallet },
  ];
  const periodControl = (<div className="period-control">
              <Tabs
                value={period}
                onChange={setPeriod}
                options={[
                  { id: "today", label: "Сегодня" },
                  { id: "week", label: "Неделя" },
                  { id: "month", label: "Месяц" },
                  { id: "all", label: "Весь период" },
                  { id: "custom", label: "Свой период" },
                ]}
              />
              {data && <div className="period-caption">
                {period === "month" ? "Последние 30 дней · " : period === "week" ? "Последние 7 дней · " : ""}
                {new Date(data.report.period.from).toLocaleDateString("ru-RU", {timeZone:data.settings.timezone || "Europe/Moscow"})}
                {" — "}
                {new Date(new Date(data.report.period.to).getTime() - 1).toLocaleDateString("ru-RU", {timeZone:data.settings.timezone || "Europe/Moscow"})}
              </div>}
              {period === "custom" && (
                <div className="date-range">
                  <input
                    aria-label="С даты"
                    type="date"
                    value={from}
                    onChange={(e) => setFrom(e.target.value)}
                  />
                  <span>—</span>
                  <input
                    aria-label="По дату"
                    type="date"
                    value={to}
                    onChange={(e) => setTo(e.target.value)}
                  />
                </div>
              )}
            </div>);
  const props = data ? { data, go, open, act, id, periodControl, reload:refresh } : undefined;
  const content = () => {
    if (!props) return null;
    switch (view) {
      case "home":
        return <Views.Home {...props} />;
      case "sales":
        return <Views.Sales {...props} />;
      case "products":
        return <Views.Products {...props} />;
      case "finances":
        return <Views.Finances {...props} />;
      case "returns":
        return <Views.Returns {...props} />;
      case "dispatch":
        return <Views.Dispatch {...props} />;
      case "product":
        return <Views.ProductDetail {...props} />;
      case "planning":
        return <Views.Planning {...props} />;
      case "shipments":
        return <Views.Shipments {...props} />;
      case "shipment":
        return <Views.ShipmentDetail {...props} />;
      case "order":
        return <Views.OrderDetail {...props} />;
      case "settings":
        return <Views.SettingsView {...props} />;
      case "settings-ozon":
        return <Views.SettingsView {...props} marketplace="ozon" />;
      case "settings-yandex":
        return <Views.SettingsView {...props} marketplace="yandex" />;
      case "product-history":
        return <Views.HistoryView data={data!} id={id!} entity="products" />;
      case "order-history":
        return <Views.HistoryView data={data!} id={id!} entity="orders" />;
      case "audit":
        return <Views.HistoryView data={data!} id={0} entity="all" />;
    }
  };
  if (!data)
    return (
      <div className="login-screen">
        <span className="brand-symbol">
          <CheckLogo />
        </span>
        <h1>
          SelCheck<span>.</span>
        </h1>
        <p>Товары. Продажи. Порядок.</p>
        <div className="login-card">
          <ShieldCheck size={28} />
          <h2>{error ? "Вход через Telegram" : "Подключаю учет…"}</h2>
          <p>{error || "Проверяю доступ и загружаю данные"}</p>
          {error && (
            <button className="secondary" onClick={() => location.reload()}>
              Попробовать снова
            </button>
          )}
        </div>
        <small>Ваш бизнес — только для вашей команды</small>
      </div>
    );
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-symbol">
            <CheckLogo />
          </span>
          SelCheck<span className="blue">.</span>
        </div>
        <p className="sidebar-label">РАБОЧЕЕ ПРОСТРАНСТВО</p>
        {nav
          .filter((n) => n.id !== "add")
          .map((n) => (
            <button
              key={n.id}
              className={view === n.id ? "active" : ""}
              onClick={() => go(n.id)}
            >
              <n.icon size={20} />
              {n.label}
            </button>
          ))}
        <button onClick={() => go("shipments")}>
          <Truck size={20} />
          Поставки
        </button>
        <button onClick={() => go("planning")}>
          <ChartNoAxesCombined size={20} />
          Планирование
        </button>
        <div className="sidebar-bottom">
          <button onClick={() => go("settings")}>
            <Settings size={20} />
            Настройки
          </button>
          <span className="user-chip">
            <span className="avatar">{data.user.name[0]}</span>
            <span>
              {data.user.name}
              <small>
                {data.user.role === "admin" ? "Администратор" : "Пользователь"}
              </small>
            </span>
          </span>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <div className="brand mobile-brand">
            <span className="brand-symbol">
              <CheckLogo />
            </span>
            SelCheck<span className="blue">.</span>
          </div>
          <span className="desktop-crumb">
            Рабочее пространство <span>/</span> Учет бизнеса
          </span>
          <div className="topbar-right">
            <span className="connection">
              <i />
              На сервере
            </span>
            <button
              className="icon-button"
              aria-label="Обновить"
              onClick={() => refresh().catch((e) => setError(e.message))}
            >
              <RefreshCw size={18} />
            </button>
            <button
              className="avatar"
              aria-label="Профиль"
              onClick={() => go("settings")}
            >
              {data.user.name[0]}
            </button>
          </div>
        </header>
        <div className="page">
          {!["home", "sales", "products", "finances"].includes(view) && (
            <button className="back-button" onClick={back}>
              <ArrowLeft size={16} />
              Назад
            </button>
          )}
          {["sales", "finances", "product"].includes(view) && (
            periodControl
          )}
          {error && !modal && (
            <div role="alert" className="error">
              {error}
              <button onClick={() => setError("")} aria-label="Скрыть ошибку">
                ×
              </button>
            </div>
          )}
          {content()}
        </div>
      </main>
      <button className="desktop-add primary" onClick={() => setQuick(true)}>
        <Plus size={18} />
        Добавить
      </button>
      <nav className="bottom-nav">
        {nav.map((n) => (
          <button
            key={n.id}
            className={
              (view === n.id ? "active " : "") +
              (n.id === "add" ? "add-button" : "")
            }
            onClick={() => (n.id === "add" ? setQuick(true) : go(n.id))}
          >
            <n.icon size={22} />
            {n.id !== "add" && <span>{n.label}</span>}
          </button>
        ))}
      </nav>
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
      {quick && (
        <Modal title="Добавить" onClose={() => setQuick(false)}>
          <div className="quick-grid">
            {[
              {
                kind: "sale",
                label: "Продажа Авито",
                icon: ShoppingBag,
                sub: "Макс или Нурик",
              },
              {
                kind: "expense",
                label: "Расход",
                icon: Receipt,
                sub: "Оплата и чек",
              },
              {
                kind: "shipment",
                label: "Поставка",
                icon: Truck,
                sub: "Закупка из Китая",
              },
              {
                kind: "writeoff",
                label: "Списание",
                icon: Package,
                sub: "Брак, потеря, личное",
              },
              {
                kind: "product",
                label: "Товар",
                icon: Plus,
                sub: "Новая модель",
              },
              {
                kind: "inventory",
                label: "Инвентаризация",
                icon: Ruler,
                sub: "Сверить склад",
              },
            ].map((q) => (
              <button key={q.kind} onClick={() => open(q.kind)}>
                <q.icon />
                <b>{q.label}</b>
                <small>{q.sub}</small>
              </button>
            ))}
          </div>
        </Modal>
      )}
      {modal && (
        <Modal
          title={titles[modal.kind] || "Действие"}
          onClose={() => {
            if (!busy) {
              setModal(undefined);
              setError("");
            }
          }}
        >
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <Forms
            key={modal.kind + modal.item?.id}
            kind={modal.kind}
            item={modal.item}
            data={data}
            save={save}
            busy={busy}
          />
        </Modal>
      )}
    </div>
  );
}
function CheckLogo() {
  return (
    <svg width="23" height="23" viewBox="0 0 24 24" fill="none">
      <path
        d="M5 7h14v14H5zM9 7V5a3 3 0 0 1 6 0v2"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path
        d="m9 14 2 2 4-5"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {location.pathname.startsWith("/print-labels/") ? <PrintLabelsPage/> : <App />}
  </React.StrictMode>,
);
