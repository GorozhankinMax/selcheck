import {ProductImage, ProductPhotoEditor} from "./product-photo";
import {LabelsButton} from "./labels";
import { OzonConnection } from "./ozon";
import { ReturnInbox, useReturns, counted } from "./return-inbox";
import { YandexConnection } from "./yandex";
import { ShipmentDocuments } from "./shipment-documents";
import { useEffect, useState, ReactNode } from "react";
import {
  Package, PackageCheck,
  Truck,
  ArrowUpRight,
  ChevronRight,
  Plus,
  Search,
  SlidersHorizontal,
  Wallet,
  History,
  Settings,
  Check,
  Box,
  ArrowLeft,
  ClipboardCheck,
  Download,
  ReceiptText,
} from "lucide-react";
import {
  Row,
  State,
  rub,
  date,
  statuses,
  locations,
  api,
  downloadDocument,
} from "./api";
import {
  Card,
  Empty,
  Heading,
  Metric,
  Money,
  Tabs,
  Chart,
  LinkRow,
} from "./ui";
export type ViewProps = {
  data: State;
  periodControl?: ReactNode;
  reload?: () => Promise<void>;
  go: (view: string, id?: number) => void;
  open: (kind: string, item?: Row) => void;
  act: (action: string, payload: Row, confirmation?: string) => Promise<void>;
  id?: number;
};
const sumUnits = (orders: Row[]) =>
  orders.reduce(
    (s, o) => s + o.items.reduce((n: number, i: Row) => n + i.quantity, 0),
    0,
  );
function OrderCard({
  o,
  data,
  go,
  select,
  checked,
}: {
  o: Row;
  data: State;
  go: ViewProps["go"];
  select?: () => void;
  checked?: boolean;
}) {
  return (
    <div className="order-row">
      {select && (
        <input
          aria-label={"Выбрать заказ " + o.id}
          type="checkbox"
          checked={checked}
          onChange={select}
        />
      )}
      <button className="order-main" onClick={() => go("order", o.id)}>
        <span
          className={
            "channel-icon " +
            data.accounts.find((a) => a.id === o.account_id)?.marketplace
          }
        >
          {data.accounts.find((a) => a.id === o.account_id)?.marketplace ===
          "ozon"
            ? "O"
            : data.accounts.find((a) => a.id === o.account_id)?.marketplace ===
                "yandex"
              ? "Я"
              : "A"}
        </span>
        <span>
          <b>
            {o.items
              .map(
                (i: Row) =>
                  `${data.products.find((p) => p.id === i.product_id)?.name} ×${i.quantity}`,
              )
              .join(", ")}
          </b>
          <small>
            {data.accounts.find((a) => a.id === o.account_id)?.name} · #
            {o.external_order_id || o.id}
          </small>
          <small>{date(o.ordered_at)}</small>
        </span>
        <span className="order-amount">
          <b>{rub(o.original_minor)}</b>
          <small className={"status " + o.internal_status}>
            {statuses[o.internal_status]}
          </small>
        </span>
      </button>
      <LabelsButton order={o} compact/>
    </div>
  );
}
const homeAmount = (minor: number) => (minor / 100).toLocaleString("ru-RU", {
  style: "currency", currency: "RUB", minimumFractionDigits: minor % 100 ? 2 : 0,
});

function PeriodResult({ total: t }: { total: Row }) {
  return (
    <>
      <details className="home-proceeds">
        <summary>
          <span>После удержаний</span>
          <strong>{t.proceeds == null ? "—" : homeAmount(t.proceeds)}</strong>
          <ChevronRight size={17} aria-hidden />
        </summary>
        <div className="proceeds-breakdown">
          {Object.entries({ozon:"Ozon", yandex:"Яндекс Маркет", avito:"Авито"}).map(([id, name]) => (
            <div key={id}><span>{name}</span><b>{rub(t.proceeds_by_marketplace?.[id])}</b></div>
          ))}
          <p>Учтены комиссии, логистика, возвраты и общие удержания площадок. Зачисления на счёт — в разделе «Движение средств».</p>
          <p>Маржа = чистая прибыль до налога ÷ сумма после удержаний × 100%.</p>
        </div>
      </details>
      <div className="home-bottom">
        <Metric label="Чистая прибыль" value={
          <span className={t.net_profit < 0 ? "negative" : "positive"}>{homeAmount(t.net_profit)}</span>
        } sub={t.preliminary ? "До налога · оценка" : "До налога"} />
        <Metric label="Маржа" value={t.proceeds_margin == null ? "—" :
          Number(t.proceeds_margin).toLocaleString("ru-RU", {minimumFractionDigits:1, maximumFractionDigits:1}) + "%"}
          sub="После удержаний" />
      </div>
    </>
  );
}

export function Returns({data,reload}:ViewProps) {
  return <ReturnInbox initial={data.return_inbox} admin={data.user.role==="admin"} reload={reload}/>;
}

export function Home({ data, go, open, periodControl }: ViewProps) {
  const {items:returns,error}=useReturns(data.return_inbox);
  const r = data.report;
  const pending = data.orders.filter((o) => o.internal_status === "RESERVED");
  return (
    <>
      <Heading
        title="Обзор бизнеса"
        action={
          <button
            className="icon-button"
            aria-label="Настройки"
            onClick={() => go("settings")}
          >
            <Settings size={21} />
          </button>
        }
      />
      <Card className="today-card">
        <div className="section-label">
          <span className="live-dot" />
          СЕГОДНЯ
          <span>
            {new Date().toLocaleDateString("ru-RU", {
              day: "numeric",
              month: "long",
              timeZone: data.settings.timezone,
            })}
          </span>
        </div>
        <div className="two home-pair">
          <Metric
            label="Заказано"
            value={homeAmount(r.today.ordered)}
            sub={`${r.today.ordered_units} шт.`}
          />
          <Metric
            label="Выкуплено"
            value={homeAmount(r.today.bought)}
            sub={`${r.today.bought_units} шт.`}
          />
        </div>
      </Card>
      <div className="home-queues">
        {pending.length > 0 && (
          <button className="dispatch-banner" onClick={() => go("dispatch")}>
            <span className="icon-tile"><Truck /></span>
            <span><b>К отправке</b><small>{counted(pending.length,["заказ","заказа","заказов"])} · {sumUnits(pending)} шт.</small></span>
            <ChevronRight />
          </button>
        )}
        {(returns.length > 0 || error) && (
          <button className="dispatch-banner" onClick={() => go("returns")}>
            <span className="icon-tile"><PackageCheck /></span>
            <span><b>{returns.length && returns.every(r=>r.collected) ? "На склад" : "К получению"}</b>
              <small>{error ? "Проверить очередь" : counted(returns.length,["возврат","возврата","возвратов"]) + " · " + returns.reduce((n,r)=>n+r.quantity,0) + " шт."}</small>
            </span>
            <ChevronRight />
          </button>
        )}
      </div>
      <Card className="home-results">
        {periodControl}
        <div className="section-title">
          <h2>За период</h2>
          <span className="muted">По дате заказа</span>
        </div>
        <div className="two home-pair">
          <Metric
            label="Заказано"
            value={homeAmount(r.total.ordered)}
            sub={`${r.total.ordered_units} шт.`}
          />
          <Metric
            label="Выкуплено"
            value={homeAmount(r.total.revenue)}
            sub={`${r.total.bought_units} шт.`}
          />
        </div>
        <PeriodResult total={r.total} />
        <Chart points={r.chart} />
      </Card>
      <div className="two compact">
        <Card>
          <Package size={20} className="blue" />
          <Metric
            label="Доступно на складе"
            value={
              data.products.reduce((s, p) => s + (p.stock.available_total??p.stock.available), 0) + " шт."
            }
          />
        </Card>
        <Card>
          <Truck size={20} className="blue" />
          <Metric
            label="В пути из Китая"
            value={
              data.products.reduce((s, p) => s + p.stock.CHINA_IN_TRANSIT, 0) +
              " шт."
            }
          />
        </Card>
      </div>
      <Card>
        <LinkRow
          icon={<Box size={19} />}
          onClick={() => go("shipments")}
          sub={`${data.shipments.filter((s) => s.status === "TRANSIT").length} текущих поставок`}
        >
          Поставки из Китая
        </LinkRow>
        <LinkRow
          icon={<ArrowUpRight size={19} />}
          onClick={() => go("planning")}
          sub="Что и сколько заказать"
        >
          Планирование закупок
        </LinkRow>

      </Card>
      {!data.products.length && (
        <Empty
          title="Начните с первого товара"
          text="Затем создайте поставку и примите ее на склад — можно будет добавлять продажи."
          action={
            <button className="primary" onClick={() => open("product")}>
              Добавить товар
            </button>
          }
        />
      )}
    </>
  );
}
export function Sales({ data, go }: ViewProps) {
  const [mp, setMp] = useState("all");
  const [status, setStatus] = useState("active");
  const period = data.report.period;
  const orders = data.orders.filter((o) => {
    const within =
      new Date(o.ordered_at) >= new Date(period.from) &&
      new Date(o.ordered_at) < new Date(period.to);
    const channel =
      mp === "all" ||
      data.accounts.find((a) => a.id === o.account_id)?.marketplace === mp;
    const matches =
      status === "all"
        ? true
        : status === "active"
          ? !["CANCELLED", "RETURNED"].includes(o.internal_status)
          : status === "returns"
            ? ["CANCELLED", "RETURNED"].includes(o.internal_status)
            : o.internal_status === status;
    return within && channel && matches;
  });
  return (
    <>
      <Heading title="Продажи" sub="Заказы, выкупы и возвраты" />
      <Card className="two">
        <Metric
          label="Заказано"
          value={rub(data.report.total.ordered)}
          sub={`${data.report.total.ordered_units} шт.`}
        />
        <Metric
          label="Выкуплено"
          value={rub(data.report.total.revenue)}
          sub={`${data.report.total.bought_units} шт.`}
        />
      </Card>
      <Tabs
        value={mp}
        onChange={setMp}
        options={[
          { id: "all", label: "Все" },
          { id: "ozon", label: "Ozon" },
          { id: "yandex", label: "Яндекс" },
          { id: "avito", label: "Авито" },
        ]}
      />
      <Tabs
        value={status}
        onChange={setStatus}
        options={[
          { id: "active", label: "Активные" },
          { id: "all", label: "Все" },
          { id: "RESERVED", label: "К отправке" },
          { id: "DELIVERY", label: "В пути" },
          { id: "BOUGHT", label: "Выкупленные" },
          { id: "returns", label: "Отмены / возвраты" },
        ]}
      />
      <Card className="list-card">
        {orders.map((o) => (
          <OrderCard key={o.id} o={o} data={data} go={go} />
        ))}
        {!orders.length && (
          <Empty text="За выбранный период и по этим фильтрам заказов нет." />
        )}
      </Card>
    </>
  );
}
export function Dispatch({ data, go, act }: ViewProps) {
  const [selected, setSelected] = useState<number[]>([]);
  const orders = data.orders.filter((o) => o.internal_status === "RESERVED");
  const picking: Row = {};
  orders.forEach((o) =>
    o.items.forEach(
      (i: Row) =>
        (picking[i.product_id] = (picking[i.product_id] || 0) + i.quantity),
    ),
  );
  async function send(ids: number[]) {
    await act(
      "order.ship",
      { ids },
      `Отметить отправленными ${ids.length} заказов / ${sumUnits(orders.filter((o) => ids.includes(o.id)))} товаров? Товар будет списан со склада.`,
    );
    setSelected([]);
  }
  return (
    <>
      <Heading
        title="К отправке"
        sub={counted(orders.length,["заказ","заказа","заказов"]) + " · " + counted(sumUnits(orders),["товар","товара","товаров"])}
      />
      <Card>
        <h2>Сегодня собрать</h2>
        {Object.entries(picking).map(([id, n]) => (
          <div className="detail-line" key={id}>
            <span>{data.products.find((p) => p.id === Number(id))?.name}</span>
            <b>{n as number} шт.</b>
          </div>
        ))}
      </Card>
      {data.accounts.map((a) => {
        const group = orders.filter((o) => o.account_id === a.id);
        return (
          group.length > 0 && (
            <div key={a.id}>
              <div className="section-title">
                <h2>
                  {a.name} · {group.length}
                </h2>
                <button
                  className="text-button"
                  onClick={() => send(group.map((o) => o.id))}
                >
                  Отправить все
                </button>
              </div>
              <Card className="list-card">
                {group.map((o) => (
                  <div key={o.id}>
                    <OrderCard
                      o={o}
                      data={data}
                      go={go}
                      checked={selected.includes(o.id)}
                      select={() =>
                        setSelected(
                          selected.includes(o.id)
                            ? selected.filter((id) => id !== o.id)
                            : [...selected, o.id],
                        )
                      }
                    />
                    <button
                      className="secondary row-action"
                      onClick={() => send([o.id])}
                    >
                      <Check size={15} />
                      Отправлено
                    </button>
                  </div>
                ))}
              </Card>
            </div>
          )
        );
      })}
      {selected.length > 0 && (
        <button
          className="primary sticky-action"
          onClick={() => send(selected)}
        >
          Отправлено · {selected.length}
        </button>
      )}
      {!orders.length && (
        <Empty
          title="Все отправлено"
          text="Новые заказы появятся здесь после создания и резервирования товара."
        />
      )}
    </>
  );
}
export function Products({ data, go, open }: ViewProps) {
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const products = data.products.filter(
    (p) =>
      (filter === "archived" ? !p.active : p.active) &&
      p.name.toLowerCase().includes(q.toLowerCase()) &&
      (filter === "all" || filter === "archived" ||
        (filter === "low" && p.planning.priority !== "normal") ||
        (filter === "transit" && p.stock.CHINA_IN_TRANSIT > 0)),
  );
  return (
    <>
      <Heading
        title="Товары"
        sub={`${data.products.filter((p) => p.active).length} моделей в ассортименте`}
        action={
          <button
            className="icon-button"
            aria-label="Добавить товар"
            onClick={() => open("product")}
          >
            <Plus />
          </button>
        }
      />
      <label className="search">
        <Search size={18} />
        <input
          placeholder="Найти товар"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      </label>
      <Tabs
        options={[
          { id: "all", label: "Все" },
          { id: "low", label: "Заканчиваются" },
          { id: "transit", label: "В пути" },
          { id: "archived", label: "Архив" },
        ]}
        value={filter}
        onChange={setFilter}
      />
      {products.map((p) => (
        <button
          key={p.id}
          className="product-card card"
          onClick={() => go("product", p.id)}
        >
          <span className="product-art">
            <ProductImage product={p}/>
          </span>
          <span className="product-copy">
            <b>{p.name}</b>
            <strong>
              {(p.stock.available_total??(p.stock.available+p.stock.MARKETPLACE_WAREHOUSE))} <small>шт. на складах</small>
            </strong>
            <small>У вас: {p.stock.own_available_total??p.stock.available} · Маркетплейсы: {p.stock.marketplace_total??p.stock.MARKETPLACE_WAREHOUSE}</small>
            <small>
              {p.stock.CHINA_IN_TRANSIT > 0
                ? `${p.stock.CHINA_IN_TRANSIT} в пути · `
                : ""}
              Заказано за 30 дней:{" "}
              {Math.round(Number(p.planning.rates["30"]) * 30)} шт.
            </small>
            <small>
              Средняя себестоимость:{" "}
              {p.average_cost_minor
                ? rub(p.average_cost_minor)
                : "нет остатков"}
            </small>
          </span>
          <ChevronRight size={18} />
        </button>
      ))}
      {!products.length && <Empty text="Добавьте товар или измените фильтр." />}
      <Card>
        <LinkRow
          icon={<ClipboardCheck size={18} />}
          onClick={() => open("inventory")}
        >
          Инвентаризация
        </LinkRow>
        <LinkRow
          icon={<ArrowUpRight size={18} />}
          onClick={() => go("planning")}
        >
          Планирование закупок
        </LinkRow>
      </Card>
    </>
  );
}
function ReportNotes({ x }: { x: Row }) {
  return <>
    {!!x.sync_errors?.length && <p className="muted">Ошибка обновления финансовых отчётов · {x.sync_errors.join(", ")}. Показаны последние доступные данные.</p>}
    {!!x.pending_units && <p className="muted">Выкупы без подтверждённой выручки · {x.pending_units} шт. Себестоимость и известные расходы уже вычтены. Прибыль уточнится после отчёта.</p>}
    {!!x.unreported_exceptions && <p className="muted">Отказы и возвраты без финансовых строк · {x.unreported_exceptions} шт. Удержания пока не подтверждены.</p>}
  </>
}
function Economy({ x }: { x: Row }) {
  return (
    <>
      <div className="two">
        <Metric
          label="Выкуплено"
          value={rub(x.revenue)}
          sub={`${x.bought_units} шт.`}
        />
        <Metric
          label="Итог за период"
          value={<Money value={x.profit} />}
          sub={`До налога${x.preliminary ? " · предварительно" : ""}${x.revenue ? " · маржа " + Number(x.margin).toFixed(1) + "%" : ""}`}
        />
      </div>
      <div className="detail-line">
        <span>Прибыль выкупленного / шт.</span>
        {x.pending_units || !x.bought_units ? <span>—</span> : <Money value={x.bought_profit / x.bought_units} />}
      </div>
      <ReportNotes x={x} />
      <p className="muted">Итог включает расходы отказов и возвратов за выбранный период. Реклама без привязки к заказу учитывается в общем итоге бизнеса.</p>
      <div className="detail-line"><span>Прибыль выкупленных заказов · {x.bought_units} шт.</span><Money value={x.bought_profit??0}/></div>
      <div className="detail-line"><span>Результат отказов и возвратов · {x.exception_units??0} шт.</span>{x.unreported_exceptions && x.unreported_exceptions === x.exception_units && !x.exception_profit ? <span>Нет данных</span> : <Money value={x.exception_profit??0}/>}</div>
      {!!x.other_profit&&<div className="detail-line"><span>Результат остальных заказов</span><Money value={x.other_profit}/></div>}
      <details><summary>По заказам · {x.orders?.length??0}</summary>
        {(x.orders??[]).map((o:Row,i:number)=><article className="line-block" key={o.order_id+"/"+i}>
          <b>{({ozon:"Ozon",yandex:"Яндекс",avito:"Авито"} as Row)[o.marketplace]||""} · {o.order_number||"Заказ № "+o.order_id}</b>
          <p>{statuses[o.status]||o.status} · {o.ordered_units} шт.</p>
          {o.financial_state==="awaiting_buyout"?<p className="muted">Ожидается выкуп. Прибыль по продаже еще не рассчитана.</p>:
           o.financial_state==="return_finance_pending"?<p className="muted">Проверяем итоговые операции по возврату. Финансовый результат предварительный.</p>:
           o.accrual_pending?<p className="muted">Ожидается финансовый отчет. Результат предварительный.</p>:null}
          {[["Выручка","revenue"],["Себестоимость","cost"],["Расходы площадки","fees"],["Относимые расходы","expenses"],["Результат до налога","profit"]].map(([label,key])=>{
            const missing = (o.financial_state==="awaiting_buyout" && ["revenue","cost","profit"].includes(key)) ||
              (o.accrual_pending && ["revenue","fees","profit"].includes(key))
            return <div className="detail-line" key={key}><span>{label}</span>{missing && !o[key] ? <span>—</span> : <Money value={o[key]??0}/>}</div>
          })}
        </article>)}
      </details>
      <details>
        <summary>Из чего складывается прибыль</summary>
        {[
          ["Выручка", "revenue"],
          ["FIFO-себестоимость", "cost"],
          ["Расходы площадки", "fees"],
          ["Относимые расходы", "expenses"],
        ].map(([label, key]) => (
          <div className="detail-line" key={key}>
            <span>{label}</span>
            <b>{rub(x[key])}</b>
          </div>
        ))}
      </details>
    </>
  );
}
export function ProductDetail({ data, id, go, open, reload }: ViewProps) {
  const p = data.products.find((p) => p.id === id);
  if (!p) return <Empty />;
  const x = data.report.groups.product_id[p.id];
  return (
    <>
      <Heading
        title={p.name}
        sub={p.sku}
        action={
          <button
            aria-label="Редактировать"
            className="icon-button"
            onClick={() => open("product", p)}
          >
            <SlidersHorizontal size={20} />
          </button>
        }
      />
      <ProductPhotoEditor product={p} reload={reload}/>
      <Card>
        <div className="stock-hero">
          <span>Доступно на вашем складе</span>
          <strong>
            {p.stock.own_available_total??p.stock.available}
            <small> шт.</small>
          </strong>
        </div>
        <div className="stock-grid">
          {Object.entries(locations)
            .filter(([k]) => k !== "available")
            .map(([key, label]) => (
              <div key={key}>
                <span>{label}</span>
                <b>{key==="OWN_WAREHOUSE"?(p.stock.own_total??p.stock[key]):key==="MARKETPLACE_WAREHOUSE"?(p.stock.marketplace_total??p.stock[key]):p.stock[key]}</b>
              </div>
            ))}
        </div>
        <p className="muted">Доступно на своем складе = новая партия − резерв + старый остаток</p>
        <div className="detail-line"><span>На складе маркетплейсов</span><b>{p.stock.marketplace_total??p.stock.MARKETPLACE_WAREHOUSE} шт.</b></div>
        <div className="detail-line"><span>Старые на своем складе</span><b>{p.stock.legacy_own??0} шт.</b></div>
        <div className="detail-line"><span>Новая партия на своем складе, доступно</span><b>{p.stock.available} шт.</b></div>
        <div className="detail-line"><span>Всего доступно на складах</span><b>{(p.stock.available_total??(p.stock.available+p.stock.MARKETPLACE_WAREHOUSE))} шт.</b></div>
      </Card>
      <div className="two">
        <button
          className="secondary"
          onClick={() => open("writeoff", { product_id: p.id })}
        >
          Списать
        </button>
        <button
          className="secondary"
          onClick={() => go("product-history", p.id)}
        >
          Движения товара
        </button>
      </div>
      <div className="section-title">
        <h2>Экономика за период</h2>
      </div>
      <Card>
        {x ? (
          <Economy x={x} />
        ) : (
          <p className="muted">Заказов за период нет.</p>
        )}
      </Card>
      <Card>
        <h2>По площадкам</h2>
        {Object.entries(
          data.report.groups.product_marketplace?.[p.id] || {},
        ).map(([mp, stats]) => (
          <details key={mp}>
            <summary>
              {({ ozon: "Ozon", yandex: "Яндекс", avito: "Авито" } as Row)[mp]}
            </summary>
            <Economy x={stats as Row} />
          </details>
        ))}
      </Card>
      <Card>
        <h2>FIFO-партии</h2>
        {p.batches
          .filter((b: Row) => b.remaining > 0)
          .map((b: Row) => (
            <div key={b.id} className="detail-line">
              <span>
                Партия #{b.id}
                <small>
                  {b.preliminary
                    ? "Предварительная стоимость"
                    : "Стоимость уточнена"}
                </small>
              </span>
              <b>
                {b.remaining} × {rub(b.unit_cost_minor)}
              </b>
            </div>
          ))}
        <div className="detail-line">
          <span>Средняя по остаткам</span>
          <b>{p.average_cost_minor ? rub(p.average_cost_minor) : "—"}</b>
        </div>
      </Card>
      <PlanningCard p={p} />
      <button className="secondary full" onClick={() => go("shipments")}>
        Связанные поставки
      </button>
    </>
  );
}
function PlanningCard({ p }: { p: Row }) {
  const x = p.planning;
  if (!x.arrivals) return <Card><h2>{p.name}</h2><p>Обновите данные для расчёта закупки.</p></Card>
  const day = (iso: string) => iso.split("-").reverse().join(".");
  const rate = (n: number) => n.toLocaleString("ru-RU", {maximumFractionDigits: 2});
  const trend = x.change == null ? "" : Math.abs(x.change) < 20 ? "Спрос стабилен" :
    (x.change > 0 ? (x.change >= 50 ? "Резкий рост" : "Рост спроса") :
      (x.change <= -50 ? "Резкий спад" : "Снижение спроса")) +
    (x.change > 0 ? " +" : " ") + x.change + "%";
  return (
    <Card>
      <div className="section-title">
        <h2>{p.name}</h2>
        <span className={"priority " + x.priority}>
          {x.overdue ? "Задержка" : x.missed ? "Риск дефицита" : x.recommended ? "К закупке" :
            !x.observed ? "Нет данных" : !x.speed ? "Нет расхода" : "В запасе"}
        </span>
      </div>
      <div className="two">
        <Metric label={x.overdue ? "Без задержанной партии" : "Если заказать сегодня"} value={x.observed ? x.recommended + " шт." : "—"}
          sub={x.reorder ? "Заказать до " + day(x.reorder) : undefined} />
        <Metric label="Заказов в день" value={x.observed ? rate(x.gross) + " шт." : "—"}
          sub={trend || "Тренд не подтверждён"} />
      </div>
      {x.overdue > 0 && <p>Проверьте поставку на {x.overdue} шт. Её срок прошёл.</p>}
      {x.missed > 0 && <p>До прихода нового заказа может не хватить ≈ {x.missed} шт.</p>}
      {x.arrivals.map((a: Row) => <div className="detail-line" key={a.day}>
        <span>Ожидаем около {day(a.day)}</span><b>{a.quantity} шт.</b>
      </div>)}
      <details>
        <summary>Как рассчитано</summary>
        <div className="detail-line"><span>Свободно сейчас</span><b>{x.free} шт.</b></div>
        <div className="detail-line"><span>Расход в день</span><b>{rate(x.speed)} шт.</b></div>
        <div className="detail-line"><span>Запаса без поставок</span><b>{x.coverage == null ? "—" : rate(x.coverage) + " дн."}</b></div>
        <p className="muted">{x.closed ? "Выкуплено " + x.keep + "% из " + x.closed + " шт. с известным исходом." : "Ещё нет завершённых продаж."} Срок доставки ≈ {x.lead_days} дн. После неё планируем запас на {x.target_days} дн. и ещё {x.safety} дн. на случай задержки. Упущенные заказы не восполняем. Количество рассчитано для заказа сегодня. К указанному сроку пересчитайте объём с учётом новых продаж.</p>
        <p className="muted">Дней в наличии по данным склада и заказов — {x.observed}{x.last && ", последний " + day(x.last)}. Сравниваем последние 7 таких дней с предыдущими 28 или доступной частью этого периода.</p>
        {x.means.map((m: number | null, i: number) => m != null && <div key={i} className="detail-line">
          <span>{["Последние 7", "Предыдущие 23", "Ещё 60"][i]} дн. · вес {x.weights[i]}</span><b>{rate(m)} шт./день</b>
        </div>)}
        <p className="muted">Усредняем темп по указанным весам. При устойчивом росте от 20% приближаем прогноз к темпу последней недели.</p>
        <h3>Прогноз и факт · шт.</h3>
        {x.history.map((h: Row) => <div className="detail-line" key={h.day}>
          <span>Неделя с {day(h.day)}</span><b>{h.expected} / {h.actual}</b>
        </div>)}
        {x.history.length < 3 && <p className="muted">После трёх полных недель в наличии выберем веса с наименьшей ошибкой.</p>}
      </details>
    </Card>
  );
}
export function Planning({ data }: ViewProps) {
  return (
    <>
      <Heading
        title="Следующая закупка"
        sub="По спросу, остаткам и срокам доставки"
      />
      {[...data.products]
        .filter((p) => p.active)
        .sort(
          (a, b) =>
            (["critical","soon","normal"].indexOf(a.planning.priority) -
             ["critical","soon","normal"].indexOf(b.planning.priority)) ||
            Number(a.planning.coverage ?? Infinity) -
            Number(b.planning.coverage ?? Infinity),
        )
        .map((p) => (
          <PlanningCard key={p.id} p={p} />
        ))}
      {!data.products.length && <Empty />}
    </>
  );
}
export function Shipments({ data, go, open }: ViewProps) {
  const [filter, setFilter] = useState("TRANSIT");
  const shipments = data.shipments.filter(
    (s) => filter === "all" || s.status === filter,
  );
  return (
    <>
      <Heading
        title="Поставки"
        sub="От закупки до собственного склада"
        action={
          <button
            className="icon-button"
            aria-label="Создать поставку"
            onClick={() => open("shipment")}
          >
            <Plus />
          </button>
        }
      />
      <Tabs
        value={filter}
        onChange={setFilter}
        options={[
          { id: "TRANSIT", label: "В пути" },
          { id: "RECEIVED", label: "Полученные" },
          { id: "all", label: "Все" },
        ]}
      />
      {shipments.map((s) => (
        <Card key={s.id}>
          <button className="order-main" onClick={() => go("shipment", s.id)}>
            <span className="icon-tile">
              <Truck />
            </span>
            <span>
              <b>Поставка {s.number}</b>
              <small>
                {data.suppliers.find((x) => x.id === s.supplier_id)?.name} ·{" "}
                {date(s.ordered_at)}
              </small>
              <small>
                {s.items.reduce((n: number, i: Row) => n + i.quantity, 0)} шт. ·{" "}
                {s.status === "TRANSIT" ? "В пути" : "Принята"}
              </small>
            </span>
            <ChevronRight size={18} />
          </button>
          <div className="detail-line">
            <span>Вложено</span>
            <b>{rub(s.economics.invested)}</b>
          </div>
          {s.delivery_minor === null && (
            <span className="tag">Доставка еще неизвестна</span>
          )}
        </Card>
      ))}
      {!shipments.length && <Empty text="Поставок с таким статусом нет." />}
    </>
  );
}
export function ShipmentDetail({ data, id, open, reload }: ViewProps) {
  const s = data.shipments.find((x) => x.id === id);
  if (!s) return <Empty />;
  const e = s.economics;
  return (
    <>
      <Heading
        title={"Поставка " + s.number}
        action={<button className="secondary" onClick={() => open("shipment_edit", s)}>Изменить</button>}
        sub={
          s.status === "TRANSIT"
            ? "Товар в пути"
            : "Принята " + date(s.received_at)
        }
      />
      <Card>
        {s.items.map((i: Row) => (
          <div className="detail-line" key={i.id}>
            <span>
              {data.products.find((p) => p.id === i.product_id)?.name}
              <small>
                {i.unit_cny_minor != null && `${(i.unit_cny_minor / 100).toLocaleString("ru-RU")} ¥ / шт. · `}
                  {i.quantity} заказано{" "}
                {i.received !== null ? `· ${i.received} принято` : ""}
              </small>
            </span>
            <b>
              {rub(i.purchase_minor)}
              <small>Доставка со страховкой и упаковкой {rub(i.delivery_minor)}</small><small>Себестоимость / шт.: {rub((i.purchase_minor + i.delivery_minor + i.direct_minor) / i.quantity)}</small>
            </b>
          </div>
        ))}
        <div className="detail-line">
          <span>Доставка</span>
          <b>
            {s.delivery_minor === null ? "Неизвестна" : rub(s.delivery_minor)}
          </b>
        </div>
        <div className="detail-line">
          <span>Прямые расходы</span>
          <b>{rub(s.direct_minor)}</b>
        </div>
        <p className="muted">{s.comment}</p>
      </Card>
      <div className="two shipment-actions">
        {s.status === "TRANSIT" && (
          <button className="primary" onClick={() => open("receive", s)}>
            Принять поставку
          </button>
        )}
        <button className="secondary" onClick={() => open("costs", s)}>
          Внести доставку
        </button>
      </div>
      {s.purchase_terms && <Card>
        <h3>Оплата закупки</h3>
        <div className="detail-line"><span>Товары в юанях</span><b>{(s.purchase_terms.goods_cny_minor / 100).toLocaleString("ru-RU")} ¥</b></div>
        <div className="detail-line"><span>Карго, {s.purchase_terms.cargo_percent}%</span><b>{(s.purchase_terms.cargo_cny_minor / 100).toLocaleString("ru-RU")} ¥</b></div>
        <div className="detail-line"><span>Курс</span><b>{s.purchase_terms.cny_rate} ₽ / ¥</b></div>
        <div className="detail-line"><span>За перевод, {s.purchase_terms.transfer_percent}%</span><b>{rub(s.purchase_terms.transfer_minor)}</b></div>
        <div className="detail-line"><span>По расчету</span><b>{rub(s.purchase_terms.expected_minor)}</b></div>
        <div className="detail-line"><span>Фактически оплачено</span><b>{rub(s.purchase_terms.actual_minor)}</b></div>
        {s.purchase_terms.actual_currency === "CNY" && <p className="muted">Оплачено {(s.purchase_terms.actual_cny_minor / 100).toLocaleString("ru-RU")} ¥ · пересчитано по курсу поставки.</p>}
        {!!s.purchase_terms.difference_minor && <p className="muted">Отличие от расчета: {rub(s.purchase_terms.difference_minor)}</p>}
      </Card>}
      {s.delivery_terms && <Card><h3>Оплата доставки</h3>{["Перевозка", "Страховка", "Упаковка"].map((label, index) => <div className="detail-line" key={label}><span>{label}</span><b>{rub(s.delivery_terms.parts_minor[index])}</b></div>)}</Card>}
      {!!s.extra_costs?.length && <Card><h3>Дополнительные расходы</h3>{s.extra_costs.map((x: Row, index: number) => <div className="detail-line" key={index}><span>{x.name}<small>{({quantity: "По количеству", weight: "По весу", volume: "По объему", purchase: "По стоимости закупки", product: "На конкретный товар"} as Row)[x.rule]}</small></span><b>{rub(Number(x.amount)*100)}</b></div>)}</Card>}
      <ShipmentDocuments key={s.id} shipment={s} reload={reload} />
      <h2>Экономика партии</h2>
      <Card>
        <div className="metrics-grid">
          <Metric label="Вложено" value={rub(e.invested)} />
          <Metric label="Оборот выкупов" value={rub(e.revenue)} />
          <Metric label="Прибыль" value={<Money value={e.profit} />} />
          <Metric
            label="ROI"
            value={e.roi ? Number(e.roi).toFixed(1) + "%" : "—"}
          />
        </div>
        <div className="detail-line">
          <span>Выкуплено / осталось на складах</span>
          <b>
            {e.bought_units} / {e.remaining} шт.
          </b>
        </div>
        {e.preliminary && (
          <p className="notice">
            Себестоимость предварительная: доставка не внесена.
          </p>
        )}
      </Card>
    </>
  );
}
export function OrderDetail({ data, id, open, act, go }: ViewProps) {
  const o = data.orders.find((o) => o.id === id);
  if (!o) return <Empty />;
  return (
    <>
      <Heading
        title={"Заказ #" + (o.external_order_id || o.id)}
        sub={data.accounts.find((a) => a.id === o.account_id)?.name}
      />
      <Card>
        <span className={"status " + o.internal_status}>
          {statuses[o.internal_status]}
        </span>
        {o.items.map((i: Row) => (
          <div className="detail-line" key={i.id}>
            <span>
              {data.products.find((p) => p.id === i.product_id)?.name} ×
              {i.quantity}
            </span>
            <b>{rub(i.price_minor * i.quantity)}</b>
          </div>
        ))}
        <div className="detail-line">
          <span>Первоначальная сумма</span>
          <b>{rub(o.original_minor)}</b>
        </div>
        {o.actual_minor !== null && (
          <div className="detail-line">
            <span>Фактический выкуп</span>
            <b>{rub(o.actual_minor)}</b>
          </div>
        )}
        <p className="muted">
          Заказ: {date(o.ordered_at)}
          <br />
          Отправка: {o.shipped_at ? date(o.shipped_at) : "—"}
          <br />
          Выкуп: {o.bought_at ? date(o.bought_at) : "—"}
        </p>
        {o.external_status && (
          <p className="muted">Внешний статус: {o.external_status}</p>
        )}
        {o.sync_source === "mock" && (
          <span className="tag">Тестовый заказ</span>
        )}
      </Card>
      <div className="action-grid">
        <LabelsButton order={o}/>
        {!["ozon","yandex"].includes(o.sync_source) && <>
        {o.internal_status === "RESERVED" && (
          <button
            className="primary"
            onClick={() =>
              act("order.ship", { ids: [o.id] }, "Товар передан в доставку?")
            }
          >
            Отправлено
          </button>
        )}
        {["DELIVERY", "BOUGHT"].includes(o.internal_status) && (
          <button className="primary" onClick={() => open("buy", o)}>
            {o.internal_status === "BOUGHT" ? "Уточнить выкуп" : "Выкуплен"}
          </button>
        )}
        {["RESERVED", "DELIVERY"].includes(o.internal_status) && (
          <button
            className="secondary"
            onClick={() =>
              act(
                "order.cancel",
                { id: o.id },
                "Отменить заказ? Если он отправлен, физический возврат нужно оформить отдельно.",
              )
            }
          >
            Отменить заказ
          </button>
        )}
        {o.shipped_at &&
          ["BOUGHT", "DELIVERY", "CANCELLED"].includes(o.internal_status) && (
            <button
              className="secondary"
              onClick={() =>
                open("return", {
                  ...o,
                  destination:
                    data.accounts.find((a) => a.id === o.account_id)
                      ?.marketplace === "avito"
                      ? "OWN_WAREHOUSE"
                      : "MARKETPLACE_WAREHOUSE",
                })
              }
            >
              Принять возврат
            </button>
          )}
        {o.internal_status === "RETURNED" && o.paid && (
          <button className="secondary" onClick={() => open("refund", o)}>
            Возврат денег
          </button>
        )}
        <button className="secondary" onClick={() => open("fee", o)}>
          Расход площадки
        </button>
        </>}
        <button className="secondary" onClick={() => go("order-history", o.id)}>
          История и FIFO
        </button>
      </div>
    </>
  );
}
export function Finances({ data, open, go, act, reload }: ViewProps) {
  const [tab, setTab] = useState("economy");
  const [taxOpen, setTaxOpen] = useState(false);
  const [fileError,setFileError]=useState("");
  async function attach(id:number,file?:File){ if(!file)return; setFileError(""); const fd=new FormData(); fd.append("file",file); try { await api(`/expenses/${id}/document`,{method:"POST",body:fd}); await reload?.(); } catch(error) {setFileError((error as Error).message);} }
  const r = data.report,
    t = r.total;
  return (
    <>
      <Heading title="Финансы" />
      {fileError && <p className="error">{fileError}</p>}
      <Tabs
        value={tab}
        onChange={setTab}
        options={[
          { id: "economy", label: "Экономика" },
          { id: "expenses", label: "Расходы" },
          { id: "cash", label: "Движение средств" },
        ]}
      />
      {tab === "economy" && (
        <>
          <Card className="profit-card">
            <div className="profit-heading">
            <Metric
              label="Чистая прибыль"
              value={<Money value={t.net_profit} />}
            />
              <button type="button" className="tax-toggle" aria-expanded={taxOpen} aria-controls="profit-tax-estimate" onClick={() => setTaxOpen(!taxOpen)}>
                <ReceiptText size={16} aria-hidden="true" />
                <span>Налог</span>
                <ChevronRight size={14} aria-hidden="true" className={taxOpen ? "tax-chevron open" : "tax-chevron"} />
              </button>
            </div>
            <div id="profit-tax-estimate" className="profit-tax-details" hidden={!taxOpen}>
              <div className="detail-line"><span>Примерный налог · Ozon + Яндекс</span><b>≈ {rub(t.tax)}</b></div>
              <div className="detail-line"><span>Ozon</span><b>{rub(t.tax_by_marketplace?.ozon ?? 0)}</b></div>
              <div className="detail-line"><span>Яндекс Маркет</span><b>{rub(t.tax_by_marketplace?.yandex ?? 0)}</b></div>
              <p className="muted">Только новые товары. Без Авито, месячных премий и уменьшения на страховые взносы. Из прибыли не вычитается.</p>
              {!!t.tax_missing_orders && <p className="muted">Оценка неполная: ожидаем расшифровку оплаты по {t.tax_missing_orders} заказам.</p>}
            </div>
          </Card>
          <Card>
            {[
              ["Оборот выкупов", "revenue"],
              ["Себестоимость FIFO", "cost"],
              ["Расходы площадок", "fees"],
              ["Относимые расходы", "expenses"],
              ["Общие / нераспределенные расходы", "general_expenses"],
              ["Брак, потери и недостачи", "losses"],
            ].map(([label, key]) => (
              <div className="detail-line" key={key}>
                <span>{label}</span>
                <b>{rub(t[key])}</b>
              </div>
            ))}
            <details className="calculation-notes">
              <summary>Как рассчитана прибыль</summary>
              <p className="muted">Прибыль указана до налога.{t.preliminary && " Расчёт предварительный."}</p>
              <ReportNotes x={t} />
            </details>
          </Card>
          {[
            ["По товарам", "product_id"],
            ["По площадкам", "marketplace"],
            ["По аккаунтам", "account_id"],
          ].map(([label, key]) => (
            <Card key={key}>
              <details>
                <summary>{label}</summary>
                {Object.entries(r.groups[key]).map(([id, x]) => (
                  <div className="economy-group" key={id}>
                    <h3>
                      {key === "product_id"
                        ? data.products.find((p) => p.id === Number(id))?.name
                        : key === "account_id"
                          ? data.accounts.find((a) => a.id === Number(id))?.name
                          : (
                              {
                                ozon: "Ozon",
                                yandex: "Яндекс",
                                avito: "Авито",
                              } as Row
                            )[id]}
                    </h3>
                    <Economy x={x as Row} />
                  </div>
                ))}
              </details>
            </Card>
          ))}
          <Card>
            <LinkRow onClick={() => go("shipments")}>По поставкам</LinkRow>
          </Card>
        </>
      )}
      {tab === "expenses" && (
        <>
          <button className="primary full" onClick={() => open("expense")}>
            <Plus size={16} />
            Добавить расход
          </button>
          <Card>
            {data.expenses
              .filter(
                (e) =>
                  new Date(e.date) >= new Date(r.period.from) &&
                  new Date(e.date) < new Date(r.period.to),
              )
              .map((e) => (
                <div className="expense-row" key={e.id}>
                  <div className="detail-line">
                    <span>
                      {e.category}
                      <small>
                        {date(e.date)}
                        {e.voided ? " · Сторнирован" : ""}
                      </small>
                      <small>{e.comment}</small>
                    </span>
                    <b>{rub(e.amount_minor)}</b>
                  </div>
                  {e.documents.map((d: Row) => (
                    <button
                      className="text-button"
                      key={d.id}
                      onClick={() =>
                        downloadDocument(d.id,d.filename).catch((x) => alert(x.message))
                      }
                    >
                      <Download size={14} />
                      {d.filename}
                    </button>
                  ))}
                  <label className="text-button">Прикрепить чек<input type="file" accept="image/png,image/jpeg,image/webp,application/pdf" onChange={ev=>attach(e.id,ev.target.files?.[0])} style={{maxWidth:170,fontSize:11,marginLeft:8}}/></label>
                  {!e.voided && (
                    <button
                      className="text-button muted"
                      onClick={() =>
                        act(
                          "expense.void",
                          { id: e.id },
                          "Сторнировать ошибочный расход? В журнале останутся исходная и обратная операции.",
                        )
                      }
                    >
                      Сторнировать
                    </button>
                  )}
                </div>
              ))}
            {!data.expenses.length && <Empty text="Расходов пока нет." />}
          </Card>
        </>
      )}
      {tab === "cash" && (
        <>
          <Card>
            <div className="two">
              <Metric label="Поступило" value={rub(r.cash_totals.in)} />
              <Metric label="Ушло" value={rub(r.cash_totals.out)} />
            </div>
            <div className="flow-total">
              <Metric
                label="Денежный поток"
                value={<Money value={r.cash_totals.flow} />}
              />
            </div>
          </Card>
          <p className="muted">Выкупы Авито автоматически учитываются как полученные деньги на дату выкупа.</p>
          <div className="section-title">
            <h2>Операции</h2>
            <button type="button" className="icon-button" aria-label="Добавить поступление с маркетплейса" title="Добавить поступление" onClick={() => open("marketplace_receipt")}>
              <Plus size={22} aria-hidden="true" />
            </button>
          </div>
          <Card>
            {[...r.cash]
              .sort((a, b) => b.date.localeCompare(a.date))
              .map((c: Row) => (
                <div className="detail-line" key={c.id}>
                  <span>
                    {c.label}
                    <small>{date(c.date)}</small>
                  </span>
                  <b>
                    <Money value={c.amount_minor} />
                  </b>
                </div>
              ))}
            {!r.cash.length && (
              <Empty text="Движений за выбранный период нет." />
            )}
          </Card>
        </>
      )}
    </>
  );
}
export function SettingsView({ data, open, go, marketplace=null }: ViewProps & {marketplace?:"ozon"|"yandex"|null}) {
  return (
    <>
      <Heading title="Настройки" sub={"Вы вошли как " + data.user.name} />
      <Card>
        <h2>Интеграции</h2>
        {data.user.role === "admin" && <>
          {!marketplace ? <div className="marketplace-launchers">
            <button className="marketplace-launch" onClick={()=>go("settings-ozon")} aria-label="Начать учет Ozon">
              <span className="marketplace-mark marketplace-mark-ozon" aria-hidden="true">O</span>
              <span className="marketplace-launch-copy"><b>Ozon</b><small>Начать учет</small></span>
              <ChevronRight size={20} aria-hidden="true"/>
            </button>
            <button className="marketplace-launch" onClick={()=>go("settings-yandex")} aria-label="Начать учет Яндекса">
              <span className="marketplace-mark marketplace-mark-yandex" aria-hidden="true">Я</span>
              <span className="marketplace-launch-copy"><b>Яндекс Маркет</b><small>Начать учет</small></span>
              <ChevronRight size={20} aria-hidden="true"/>
            </button>
          </div> : <div className="marketplace-setup form">
            {marketplace==="ozon"?<OzonConnection products={data.products} settings={data.settings}/>:<YandexConnection/>}
          </div>}
        </>}
        {data.mock_enabled && (
          <button className="secondary full" onClick={() => open("mock")}>
            Создать тестовый заказ
          </button>
        )}
      </Card>
      <Card>
        <h2>Пользователи</h2>
        {data.users.map((u) => (
          <button
            className="link-row"
            key={u.id}
            onClick={() => data.user.role === "admin" && open("user", u)}
          >
            <span className="avatar">{u.name[0]}</span>
            <span>
              <b>{u.name}</b>
              <small>
                {u.role === "admin" ? "Администратор" : "Пользователь"}
                {u.active ? "" : " · отключен"}
              </small>
            </span>
            {data.user.role === "admin" && <ChevronRight size={18} />}
          </button>
        ))}
        {data.user.role === "admin" && (
          <button className="text-button" onClick={() => open("user")}>
            Добавить пользователя
          </button>
        )}
      </Card>
      <Card>
        {data.user.role === "admin" && (
          <LinkRow
            icon={<Settings size={18} />}
            onClick={() => open("settings")}
          >
            Учёт, налог и закупки
          </LinkRow>
        )}
        <LinkRow icon={<History size={18} />} onClick={() => go("audit")}>
          История изменений
        </LinkRow>
      </Card>
      <p className="muted center">
        SelCheck · {__APP_VERSION__}<br />
        <small>Сборка {__BUILD_ID__}</small>
      </p>
    </>
  );
}
export function HistoryView({
  data,
  id,
  entity,
}: {
  data: State;
  id: number;
  entity: string;
}) {
  const [history, setHistory] = useState<Row>();
  const [error, setError] = useState("");
  useEffect(() => {
    api(`/history/${entity}/${id}`)
      .then(setHistory)
      .catch((e) => setError(e.message));
  }, [entity, id]);
  return (
    <>
      <Heading
        title={entity === "products" ? "Движения товара" : "История изменений"}
      />
      {error && <p className="error">{error}</p>}
      {history?.movements && (
        <Card>
          {history.movements.map((m: Row) => (
            <div className="detail-line" key={m.id}>
              <span>
                {locations[m.location] || m.location}
                <small>
                  {m.reason} · {date(m.created_at)}
                </small>
                <small>{m.comment}</small>
              </span>
              <b className={m.quantity < 0 ? "negative" : "positive"}>
                {m.quantity > 0 ? "+" : ""}
                {m.quantity}
              </b>
            </div>
          ))}
        </Card>
      )}
      {history?.allocations?.length > 0 && (
        <Card>
          <h2>FIFO</h2>
          {history?.allocations.map((a: Row) => (
            <div className="detail-line" key={a.id}>
              <span>Партия #{a.batch_id}</span>
              <b>{a.quantity} шт.</b>
            </div>
          ))}
        </Card>
      )}
      {history?.audit.map((a: Row) => (
        <Card key={a.id}>
          <b>
            {data.users.find((u) => u.id === a.actor_id)?.name} · {a.action}
          </b>
          <p className="muted">
            {date(a.created_at)} · {a.entity} #{a.entity_id}
          </p>
          <details>
            <summary>Изменения</summary>
            <pre>
              {JSON.stringify({ было: a.before, стало: a.after }, null, 2)}
            </pre>
          </details>
        </Card>
      ))}
      {!history && !error && <p className="muted">Загружаю историю…</p>}
    </>
  );
}
