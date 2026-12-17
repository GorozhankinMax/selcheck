import { OzonLinks } from "./ozon-links";
import { YandexLinks } from "./yandex-links";
import type { Attachment } from "./api";
import { FilePicker } from "./shipment-documents";
import { useState, useEffect, FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { State, Row, today, iso, rub, api } from "./api";

type Props = {
  kind: string;
  item?: Row;
  data: State;
  save: (action: string, payload: Row, file?: File | Attachment[]) => Promise<void>;
  busy: boolean;
};
export const titles: Row = {
  sale: "Продажа Авито",
  mock: "Тестовый заказ",
  product: "Товар",
  shipment: "Новая поставка",
  shipment_edit: "Редактировать поставку",
  receive: "Приемка поставки",
  costs: "Доставка и себестоимость",
  buy: "Фактический выкуп",
  return: "Физический возврат",
  expense: "Добавить расход",
  writeoff: "Списание товара",
  inventory: "Инвентаризация",
  settings: "Настройки учета",
  user: "Пользователь",
  fee: "Расход площадки",
  refund: "Возврат денег",
  marketplace_receipt: "Поступление с маркетплейса",
};
export function Forms({ kind, item = {}, data, save, busy }: Props) {
  const [v, setV] = useState<Row>(() => ({
    date: today(),
    currency: kind === "shipment" || item.purchase_terms ? "CNY" : "RUB",
    cargo_percent: item.purchase_terms?.cargo_percent ?? "0",
    transfer_percent: item.purchase_terms?.transfer_percent ?? "0",
    cny_rate: item.purchase_terms?.cny_rate ?? "",
    actual_paid: item.purchase_terms ? String(item.purchase_terms.actual_minor / 100) : "",
    actual_payment_currency: item.purchase_terms?.actual_currency ?? "RUB",
    actual_paid_cny: item.purchase_terms?.actual_cny_minor == null ? "" : String(item.purchase_terms.actual_cny_minor / 100),
    quantity: 1,
    weight_g: 0,
    length_mm: 0,
    width_mm: 0,
    height_mm: 0,
    target_days: 30,
    lead_days: 22,
    reason: "DEFECT",
    destination: "OWN_WAREHOUSE",
    category: "Прочее",
    rule: "revenue",
    marketplace: kind === "marketplace_receipt" ? "ozon" : "",
    product_ids: [],
    period_start: new Date().toISOString().slice(0, 7) + "-01",
    period_end: new Date(
      new Date().getFullYear(),
      new Date().getMonth() + 1,
      1,
    ).toLocaleDateString("sv-SE"),
    account_id: data.accounts.find(
      (a) => a.marketplace === (kind === "mock" ? "ozon" : "avito"),
    )?.id,
    product_id: data.products.find((p) => p.active)?.id || "",
    kind: "logistics",
    role: "user",
    active: true,
    ...item,
    ...(kind === "buy"
      ? {
          actual: String((item.actual_minor ?? item.original_minor ?? 0) / 100),
          date: item.bought_at ? new Date(new Date(item.bought_at).getTime() - new Date(item.bought_at).getTimezoneOffset() * 60000).toISOString().slice(0, 16) : today(),
          tax_base: item.tax_base_minor == null ? "" : String(item.tax_base_minor / 100),
        }
      : {}),
    ...(kind === "costs"
      ? {
          delivery:
            item.delivery_minor === null
              ? ""
              : String((item.delivery_minor || 0) / 100),
          direct: String((item.direct_minor || 0) / 100),
 total_usd: item.delivery_terms?.total_usd ?? "", insurance_usd: item.delivery_terms?.insurance_usd ?? "0", packaging_usd: item.delivery_terms?.packaging_usd ?? "0",
        }
      : {}),
    ...(kind === "shipment_edit" ? {
      supplier: data.suppliers.find(s => s.id === item.supplier_id)?.name || "",
      date: new Date(new Date(item.ordered_at).getTime() - new Date(item.ordered_at).getTimezoneOffset() * 60000).toISOString().slice(0, 16),
    } : {}),
    ...(kind === "settings" ? { safety_days: 10, planning_alerts: false, ...data.settings } : {}),

  }));
  const [lines, setLines] = useState<Row[]>(() =>
    kind === "shipment_edit" ? item.items.map((i: Row) => ({...i, unit_cost: String(item.purchase_terms ? i.unit_cny_minor / 100 : i.purchase_minor / i.quantity / 100)})) : kind === "inventory"
      ? data.products
          .filter((p) => p.active)
          .map((p) => ({
            product_id: p.id,
            expected: p.stock.OWN_WAREHOUSE,
            actual: p.stock.OWN_WAREHOUSE,
            unit_cost: "",
          }))
      : kind === "receive"
        ? item.items.map((i: Row) => ({ ...i, received: i.quantity }))
        : kind === "costs"
          ? item.items.map((i: Row) => ({
              ...i,
              amount: String((i.delivery_minor || 0) / 100),
            }))
          : [
              {
                product_id:
                  item.product_id ||
                  data.products.find((p) => p.active)?.id ||
                  "",
                quantity: 1,
                price: "",
                unit_cost: "",
              },
            ],
  );
  const purchaseEditable = kind === "shipment" || (kind === "shipment_edit" && item.status === "TRANSIT" && item.delivery_minor === null && !item.direct_minor);
  const quoteBody = purchaseEditable && v.currency === "CNY" ? JSON.stringify({
    items: lines.map(l => ({quantity: Number(l.quantity), unit_cost: l.unit_cost})),
    cny_rate: v.cny_rate, cargo_percent: v.cargo_percent, transfer_percent: v.transfer_percent, actual_paid: v.actual_paid,
    actual_payment_currency:v.actual_payment_currency,actual_paid_cny:v.actual_paid_cny,
  }) : "";
  const [quote, setQuote] = useState<{body: string; value?: Row; error?: string}>({body: ""});
  useEffect(() => {
    if (!quoteBody) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api("/shipments/quote", {method: "POST", body: quoteBody, signal: controller.signal})
        .then(value => { if (!controller.signal.aborted) setQuote({body: quoteBody, value}); })
        .catch(error => { if (!controller.signal.aborted) setQuote({body: quoteBody, error: error.message}); });
    }, 350);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [quoteBody]);
  const currentQuote = quote.body === quoteBody ? quote.value : undefined;
  const [extraCosts, setExtraCosts] = useState<Row[]>(() => item.extra_costs ?? (item.direct_minor ? [{name: "Ранее внесенные прямые расходы", amount: String(item.direct_minor/100), rule: "purchase"}] : []));
  const changeExtra = (index: number, key: string, value: any) => setExtraCosts(old => old.map((x,i) => i === index ? {...x,[key]:value} : x));
  const [ozonLinks, setOzonLinks] = useState<number[]>(() => (item.ozon_links ?? []).map((x: Row) => x.external_id));
  const [yandexLinks, setYandexLinks] = useState<Row[]>(() => item.yandex_links ?? []);
  const [file, setFile] = useState<File>();
  const [shipmentFiles, setShipmentFiles] = useState<Attachment[]>([]);

  const set = (k: string, x: any) => {
    setV({ ...v, [k]: x });
  };
  const field = (
    key: string,
    label: string,
    type = "text",
    required = true,
    hint?: string,
  ) => (
    <label key={key}>
      {label}
      <input
        required={required}
        type={type}
        value={v[key] ?? ""}
        onChange={(e) => set(key, e.target.value)}
        inputMode={type === "number" ? "decimal" : undefined}
        step={type === "number" ? "any" : undefined}
        min={type === "number" ? 0 : undefined}
      />
      {hint && <small>{hint}</small>}
    </label>
  );
  const select = (key: string, label: string, options: Row[]) => (
    <label>
      {label}
      <select
        required={!["marketplace", "shipment_id"].includes(key)}
        value={v[key] ?? ""}
        onChange={(e) => set(key, e.target.value)}
      >
        {options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.name}
          </option>
        ))}
      </select>
    </label>
  );
  const products = data.products.filter((p) => p.active);
  const pName = (id: number) =>
    data.products.find((x) => x.id === Number(id))?.name;
  const updateLine = (ix: number, key: string, value: any) =>
    setLines(lines.map((x, i) => (i === ix ? { ...x, [key]: value } : x)));
  const lineEditor = (shipment = false) => (
    <div className="line-editor">
      {lines.map((l, i) => (
        <div className="line-block" key={i}>
          <label>
            Товар
            <select
              required
              value={l.product_id}
              onChange={(e) =>
                updateLine(i, "product_id", Number(e.target.value))
              }
            >
              <option value="">Выберите товар</option>
              {products.map((p) => (
                <option value={p.id} key={p.id}>
                  {p.name} · {p.stock.available} шт.
                </option>
              ))}
            </select>
          </label>
          <div className="form-grid">
            <label>
              Количество
              <input
                type="number"
                min="1"
                step="1"
                required
                value={l.quantity}
                onChange={(e) => updateLine(i, "quantity", e.target.value)}
              />
            </label>
            <label>
              {shipment ? "Закупка / шт., ¥" : "Цена / шт., ₽"}
              <input
                required
                type="number"
                min="0"
                step="0.01"
                value={l[shipment ? "unit_cost" : "price"]}
                onChange={(e) =>
                  updateLine(
                    i,
                    shipment ? "unit_cost" : "price",
                    e.target.value,
                  )
                }
              />
            </label>
          </div>
          {shipment && <small>Вес и размеры используются из карточки товара. Изменения карточки пересчитают поставки.</small>}
          {lines.length > 1 && (
            <button
              type="button"
              className="text-button negative"
              onClick={() => setLines(lines.filter((_, ix) => ix !== i))}
            >
              <Trash2 size={14} />
              Убрать позицию
            </button>
          )}
        </div>
      ))}
      <button
        className="secondary"
        type="button"
        onClick={() =>
          setLines([
            ...lines,
            {
              product_id: products[0]?.id || "",
              quantity: 1,
              price: "",
              unit_cost: "",
            },
          ])
        }
      >
        <Plus size={16} /> Еще товар
      </button>
    </div>
  );
  const purchaseFields = <>
    <div className="form-grid">
      {field("cargo_percent", "Комиссия карго, %", "number")}
      {field("cny_rate", "Курс: ₽ за 1 ¥", "number")}
    </div>
    {field("transfer_percent", "Комиссия за перевод, %", "number", true, "Начисляется на рублевую сумму с учетом комиссии карго.")}
    <div className="purchase-summary" aria-live="polite">
      {currentQuote ? <>
        <div className="detail-line"><span>Товары</span><b>{(currentQuote.goods_cny_minor / 100).toLocaleString("ru-RU")} ¥</b></div>
        <div className="detail-line"><span>Комиссия карго</span><b>{(currentQuote.cargo_cny_minor / 100).toLocaleString("ru-RU")} ¥</b></div>
        <div className="detail-line"><span>По курсу, с карго</span><b>{rub(currentQuote.converted_minor)}</b></div>
        <div className="detail-line"><span>За перевод</span><b>{rub(currentQuote.transfer_minor)}</b></div>
        <div className="detail-line"><span>Итого по расчету</span><b>{rub(currentQuote.expected_minor)}</b></div>
      </> : <p className="muted">{quote.body === quoteBody && quote.error ? quote.error : "Заполните цены и курс для расчета."}</p>}
    </div>
    {select("actual_payment_currency", "Валюта фактической оплаты", [{id:"RUB",name:"Рубли · ₽"},{id:"CNY",name:"Юани · ¥"}])}
    {v.actual_payment_currency === "CNY" ? <>
      {field("actual_paid_cny", "Фактически оплачено, ¥", "number", true, "Полная фактическая оплата в юанях, уже с комиссиями, без доставки. Переводим в рубли по курсу поставки; комиссии повторно не добавляются.")}
      <div className="detail-line" aria-live="polite"><span>В рублях по курсу поставки</span><b>{currentQuote?.actual_minor != null ? rub(currentQuote.actual_minor) : "Укажите оплату и курс"}</b></div>
    </> : field("actual_paid", "Фактически оплачено, ₽", "number", true, "Общая оплата за товары с обеими комиссиями, без доставки. Именно эта сумма попадет в расходы и себестоимость.")}
    {currentQuote?.difference_minor != null && currentQuote.difference_minor !== 0 && <p className="notice">Отличие от расчета: {rub(currentQuote.difference_minor)}. Фактическая оплата распределяется между товарами пропорционально их стоимости в юанях.</p>}
  </>;
  async function submit(e: FormEvent) {
    e.preventDefault();
    let action = "",
      payload: Row = { ...v };
    switch (kind) {
      case "product":
        action = "product.save";
        payload = {...v, ozon_links: ozonLinks, yandex_links: yandexLinks};
        break;
      case "sale":
      case "mock":
        action = kind === "mock" ? "mock.order" : "order.create";
        payload = {
          ...v,
          account_id: Number(v.account_id),
          date: iso(v.date),
          items: lines.map((l) => ({
            ...l,
            product_id: Number(l.product_id),
            quantity: Number(l.quantity),
          })),
        };
        break;
      case "shipment_edit":
        action = "shipment.update";
        payload = { id: item.id, edit_token: item.edit_token, number: v.number, supplier: v.supplier, date: v.date === new Date(new Date(item.ordered_at).getTime() - new Date(item.ordered_at).getTimezoneOffset() * 60000).toISOString().slice(0, 16) ? item.ordered_at : iso(v.date), comment: v.comment,
          ...(item.status === "TRANSIT" && item.delivery_minor === null && !item.direct_minor ? {currency: v.currency, cny_rate: v.cny_rate, cargo_percent: v.cargo_percent, transfer_percent: v.transfer_percent, actual_paid: v.actual_paid, actual_payment_currency:v.actual_payment_currency, actual_paid_cny:v.actual_paid_cny, items: lines.map(l => ({id: l.id, product_id: Number(l.product_id), quantity: Number(l.quantity), unit_cost: l.unit_cost}))} : {}) };
        break;
      case "shipment":
        action = "shipment.create";
        payload = {
          ...v,
          date: iso(v.date),
          items: lines.map((l) =>
            Object.fromEntries(
              Object.entries({
                ...l,
                product_id: Number(l.product_id),
                quantity: Number(l.quantity),
              }).filter(
                ([k, val]) => !["price"].includes(k) && String(val) !== "",
              ),
            ),
          ),
        };
        break;
      case "receive":
        action = "shipment.receive";
        payload = {
          id: item.id,
          date: iso(v.date),
          items: lines.map((l) => ({ id: l.id, received: Number(l.received) })),
        };
        break;
      case "costs":
        action = "shipment.costs";
        payload = {
          id: item.id,
          delivery: v.delivery,
          extra_costs: extraCosts,
          date: iso(v.date),
          total_usd: v.total_usd, insurance_usd: v.insurance_usd, packaging_usd: v.packaging_usd,
        };
        break;
      case "marketplace_receipt":
        action = "finance.marketplace_receipt";
        payload = {marketplace:v.marketplace,amount:v.amount,date:iso(v.date),reference:v.reference,comment:v.comment};
        break;
      case "buy":
        action = "order.buy";
        payload = {
          id: item.id,
          actual: v.actual,
          date: iso(v.date),
          tax_base: v.tax_base,
          finance_final: v.finance_final,
        };
        break;
      case "return":
        action = "order.return";
        payload = {
          id: item.id,
          destination: v.destination,
          comment: v.comment,
        };
        break;
      case "writeoff":
        action = "inventory.writeoff";
        payload = {
          ...v,
          product_id: Number(v.product_id || products[0]?.id),
          quantity: Number(v.quantity),
        };
        break;
      case "inventory":
        action = "inventory.count";
        payload = {
          comment: v.comment,
          items: lines.map((l) => ({
            ...l,
            actual: Number(l.actual),
            ...(l.unit_cost === "" ? { unit_cost: undefined } : {}),
          })),
        };
        break;
      case "expense":
        action = "expense.create";
        payload = {
          ...v,
          date: iso(v.date),
          shipment_id: v.shipment_id ? Number(v.shipment_id) : null,
          ...(v.category === "Продвижение Авито"
            ? {
                period_start: iso(v.period_start),
                period_end: iso(v.period_end),
              }
            : {}),
        };
        break;
      case "settings":
        action = "settings.save";
        payload = {
          tax_bps: Number(v.tax_bps),
          tax_basis: v.tax_basis,
          timezone: v.timezone,
          safety_days: Number(v.safety_days),
          planning_alerts: v.planning_alerts,
        };
        break;
      case "user":
        action = "user.save";
        payload = { ...v, telegram_id: Number(v.telegram_id) };
        break;
      case "fee":
        action = "finance.transaction";
        payload = {
          id: item.id,
          kind: v.kind || "logistics",
          amount: v.amount,
        };
        break;
      case "refund":
        action = "finance.refund";
        payload = { id: item.id, amount: v.amount, date: iso(v.date) };
        break;
    }
    await save(action, payload, kind === "shipment" ? shipmentFiles : file);
  }
  return (
    <form className="form" onSubmit={submit}>
      {(kind === "sale" || kind === "mock") && (
        <>
          {select(
            "account_id",
            "Канал",
            data.accounts.filter((a) =>
              kind === "mock"
                ? a.marketplace !== "avito"
                : a.marketplace === "avito",
            ),
          )}
          {kind === "mock" && (
            <>
              <p className="notice">
                Тестовый заказ будет создан в текущей базе и повлияет на учет.
                Используйте отдельную тестовую базу.
              </p>
              {field("external_order_id", "Внешний номер заказа")}
            </>
          )}
          {lineEditor()}
          {field("date", "Дата заказа", "datetime-local")}
        </>
      )}
      {kind === "product" && (
        <>
          {field("name", "Название")}
          {field("sku", "Артикул")}
          <OzonLinks selected={ozonLinks} onChange={setOzonLinks} products={data.products} currentId={item.id} initial={item.ozon_links ?? []} disabled={busy || data.user?.role !== "admin"}/>
          <YandexLinks selected={yandexLinks} onChange={setYandexLinks} disabled={busy || data.user?.role !== "admin"}/>
          <div className="form-grid">
            {field("weight_g", "Вес, г", "number")}
            {field("length_mm", "Длина, мм", "number")}
            {field("width_mm", "Ширина, мм", "number")}
            {field("height_mm", "Высота, мм", "number")}
            {field("lead_days", "Срок доставки, дней", "number")}
            {field("target_days", "Целевой запас, дней", "number")}
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={v.active}
              onChange={(e) => set("active", e.target.checked)}
            />
            Активный товар
          </label>
        </>
      )}
      {kind === "shipment_edit" && (
        <>
          {field("number", "Номер поставки")}
          {field("supplier", "Поставщик")}
          {field("date", "Дата оплаты товара", "datetime-local")}
          {item.status === "TRANSIT" && item.delivery_minor === null && !item.direct_minor ? <>
            {v.currency !== "CNY" && <div className="notice"><p>Эта поставка записана в рублях. Для расчета с комиссиями внесите цены в юанях заново.</p><button type="button" className="secondary" onClick={() => {
              setV({...v, currency: "CNY", actual_paid: String(item.items.reduce((sum: number, i: Row) => sum + i.purchase_minor, 0) / 100)});
              setLines(lines.map(l => ({...l, unit_cost: ""})));
            }}>Внести расчет в юанях</button></div>}
            {lines.map((l, i) => <div className="line-block" key={l.id ?? `new-${i}`}>
              {l.id ? <b>{pName(l.product_id)}</b> : <label>Товар<select required value={l.product_id} onChange={e => updateLine(i, "product_id", Number(e.target.value))}><option value="">Выберите товар</option>{products.filter(p => !lines.some((other, ix) => ix !== i && Number(other.product_id) === p.id)).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>}
              <div className="form-grid">
                <label>Количество<input type="number" min="1" step="1" required value={l.quantity} onChange={e => updateLine(i, "quantity", e.target.value)} /></label>
                <label>Закупка / шт., {v.currency === "CNY" ? "¥" : "₽"}<input type="number" min="0" step="0.01" required value={l.unit_cost} onChange={e => updateLine(i, "unit_cost", e.target.value)} /></label>
              </div>
              <button type="button" className="text-button negative" disabled={busy || lines.length === 1} onClick={() => setLines(lines.filter((_, index) => index !== i))} aria-label={`Удалить ${pName(l.product_id)} из поставки`}><Trash2 size={16}/> Удалить из поставки</button>
            </div>)}
            <button type="button" className="secondary" disabled={busy} onClick={() => setLines([...lines, {product_id: "", quantity: 1, unit_cost: ""}])}><Plus size={16}/> Еще товар</button>
            <p className="muted">После удаления товара проверьте фактически оплаченную сумму закупки.</p>
            {v.currency === "CNY" && purchaseFields}
            <p className="notice">Исправление количества обновит товар в пути. Сумма и дата закупки будут скорректированы в денежном журнале с сохранением прежних записей. Указывайте фактически оплаченную закупку.</p>
          </> : <p className="notice">После приемки или распределения доставки здесь доступны только реквизиты. Остатки исправляются инвентаризацией, доставка — отдельной операцией.</p>}
          {field("comment", "Комментарий", "text", false)}
        </>
      )}
      {kind === "shipment" && (
        <>
          {field("number", "Номер поставки")}
          {field("supplier", "Поставщик")}
          <FilePicker files={shipmentFiles} onChange={setShipmentFiles} disabled={busy} />
          {field("date", "Дата оплаты товара", "datetime-local")}
          {lineEditor(true)}
          {purchaseFields}
          <p className="notice">
            Оплата товара будет записана в движение средств. Доставку можно
            добавить после приемки.
          </p>
          {field("comment", "Комментарий", "text", false)}
        </>
      )}
      {kind === "receive" && (
        <>
          {lines.map((l, i) => (
            <label key={l.id}>
              {pName(l.product_id)} · заказано {l.quantity}
              <input
                required
                type="number"
                min="0"
                max={l.quantity}
                step="1"
                value={l.received}
                onChange={(e) => updateLine(i, "received", e.target.value)}
              />
            </label>
          ))}
          {field("date", "Дата фактической приемки", "datetime-local")}
          <p className="notice">
            Недостача будет сохранена отдельно. Товары станут доступны сразу.
          </p>
        </>
      )}
      {kind === "costs" && (
        <>
          {field("delivery", "Фактически оплаченная доставка, ₽", "number")}
          {field("date", "Дата оплаты / корректировки", "datetime-local")}
          {field("total_usd", "Общий счет, $", "number")}
          {field("insurance_usd", "В том числе страховка, $", "number")}
          {field("packaging_usd", "В том числе упаковка, $", "number")}
          <p className="muted">Оплата в рублях включает перевозку, страховку и упаковку. Страховка распределяется по стоимости закупки, упаковка — по количеству.</p>
          <section className="delivery-extras" aria-label="Дополнительные расходы">
<h3>Дополнительные расходы</h3>
          <p className="muted">Сверх общей оплаты доставки. Не добавляйте сюда уже включенные расходы.</p>
          {extraCosts.map((expense, index) => <div className="line-block" key={index}>
            <label>Название расхода<input required maxLength={200} value={expense.name} onChange={e => changeExtra(index, "name", e.target.value)}/></label>
            <label>Сумма, ₽<input required type="number" min="0" step="0.01" value={expense.amount} onChange={e => changeExtra(index, "amount", e.target.value)}/></label>
            <label>Распределение<select value={expense.rule} onChange={e => changeExtra(index, "rule", e.target.value)}>
              <option value="quantity">По количеству — поровну на сумку</option><option value="weight">По весу</option><option value="volume">По объему</option><option value="purchase">По стоимости закупки с комиссиями</option><option value="product">На конкретный товар</option>
            </select></label>
            {expense.rule === "product" && <label>Товар<select required value={expense.product_id ?? ""} onChange={e => changeExtra(index, "product_id", Number(e.target.value))}><option value="">Выберите товар</option>{item.items.map((i: Row) => <option key={i.product_id} value={i.product_id}>{pName(i.product_id)}</option>)}</select></label>}
            <button type="button" className="text-button negative" onClick={() => setExtraCosts(extraCosts.filter((_,i) => i !== index))}><Trash2 size={14}/> Убрать расход</button>
          </div>)}
          <button type="button" className="secondary" onClick={() => setExtraCosts([...extraCosts,{name: "", amount: "", rule: "quantity"}])}><Plus size={16}/> Добавить расход</button>
                    </section>
          <p className="notice">
            При корректировке денежный журнал отражает разницу. Себестоимость
            ранее проданного товара пересчитается.
          </p>
        </>
      )}
      {kind === "marketplace_receipt" && <>
        <p className="muted">Укажите деньги, которые уже поступили на ваш счет. Запись учитывается в движении средств и не увеличивает прибыль повторно.</p>
        {select("marketplace", "Маркетплейс", [{id:"ozon",name:"Ozon"},{id:"yandex",name:"Яндекс Маркет"}])}
        {field("amount", "Поступило на счет, ₽", "number")}
        {field("date", "Дата поступления", "datetime-local")}
        {field("reference", "Номер платежного документа", "text", false, "Необязательно. Поможет избежать повторного внесения выплаты.")}
        {field("comment", "Комментарий", "text", false)}
      </>}
      {kind === "buy" && (
        <>
          <p className="muted">
            Первоначальный заказ: {rub(item.original_minor)}
          </p>
          {field(
            "actual",
            "Фактический доход, ₽",
            "number",
            true,
            "Авито: после удержаний. Ozon / Яндекс: до комиссий, которые вносятся отдельно.",
          )}
          {field("date", "Дата выкупа", "datetime-local")}
          {data.accounts.find((a) => a.id === item.account_id)?.marketplace === "avito" ?
            <p className="muted">При подтверждении выкупа деньги автоматически учитываются как полученные на эту дату.</p> : <details>
            <summary>Финальные данные</summary>
            {data.accounts.find((a) => a.id === item.account_id)?.marketplace !== "avito" && field(
              "tax_base",
              "Подтвержденная налоговая база, ₽",
              "number",
              false,
            )}
            <label className="check">
              <input
                type="checkbox"
                checked={
                  v.finance_final ??
                  data.accounts.find((a) => a.id === item.account_id)
                    ?.marketplace === "avito"
                }
                onChange={(e) => set("finance_final", e.target.checked)}
              />
              Все начисления получены
            </label>
          </details>}
        </>
      )}
      {kind === "return" && (
        <>
          {select("destination", "Где товар физически принят", [
            {
              id: "OWN_WAREHOUSE",
              name: "Собственный склад — пригоден к продаже",
            },
            { id: "MARKETPLACE_WAREHOUSE", name: "Склад маркетплейса" },
            { id: "DEFECTIVE", name: "Собственный склад — брак" },
          ])}
          {field("comment", "Комментарий", "text", false)}
          <p className="notice">
            Оформляйте после подтверждения местонахождения. Выкуп и прибыль
            продажи будут сняты, невозмещенные расходы сохранятся.
          </p>
        </>
      )}
      {kind === "writeoff" && (
        <>
          {select("product_id", "Товар", products)}
          {field("quantity", "Количество", "number")}
          {select("reason", "Причина", [
            { id: "DEFECT", name: "Брак" },
            { id: "LOSS", name: "Потеря" },
            { id: "PERSONAL", name: "Личное использование" },
            { id: "OTHER", name: "Другое" },
          ])}
          {field("comment", "Комментарий", "text", false)}
        </>
      )}
      {kind === "inventory" && (
        <>
          <p className="notice">
            Считайте весь собственный склад, включая резерв. Изменения создадут
            новые движения.
          </p>
          {lines.map((l, i) => (
            <div className="line-block" key={l.product_id}>
              <b>{pName(l.product_id)}</b>
              <small>По системе: {l.expected}</small>
              <label>
                Фактически
                <input
                  required
                  type="number"
                  min="0"
                  step="1"
                  value={l.actual}
                  onChange={(e) => updateLine(i, "actual", e.target.value)}
                />
              </label>
              {Number(l.actual) > l.expected && (
                <label>
                  Себестоимость найденной единицы, ₽
                  <input
                    required
                    type="number"
                    min="0"
                    step="0.01"
                    value={l.unit_cost}
                    onChange={(e) => updateLine(i, "unit_cost", e.target.value)}
                  />
                </label>
              )}
            </div>
          ))}
          {field("comment", "Комментарий", "text", false)}
        </>
      )}
      {kind === "expense" && (
        <>
          {field("amount", "Сумма, ₽", "number")}
          {select(
            "category",
            "Категория",
            [
              "Продвижение Авито",
              "Каршеринг",
              "Упаковка",
              "Налог",
              "Прочее",
            ].map((x) => ({ id: x, name: x })),
          )}
          {field("date", "Дата оплаты", "datetime-local")}
          {field("comment", "Комментарий", "text", false)}
          {v.category === "Продвижение Авито" && (
            <>
              <div className="form-grid">
                {field("period_start", "Период с", "date")}
                {field("period_end", "До, не включая", "date")}
              </div>
              {select("rule", "Распределение", [
                { id: "quantity", name: "По количеству успешных выкупов" },
                { id: "revenue", name: "Пропорционально выручке" },
              ])}
            </>
          )}
          <details open={v.category === "Продвижение Авито"}>
            <summary>К чему отнести</summary>
            {select("marketplace", "Площадка", [
              { id: "", name: "Бизнес в целом" },
              { id: "avito", name: "Авито" },
              { id: "ozon", name: "Ozon" },
              { id: "yandex", name: "Яндекс" },
            ])}
            <label>
              Товары <small>Не выбирать — все товары / общий расход</small>
              <div className="check-list">
                {products.map((p) => (
                  <label className="check" key={p.id}>
                    <input
                      type="checkbox"
                      checked={v.product_ids.includes(p.id)}
                      onChange={(e) =>
                        set(
                          "product_ids",
                          e.target.checked
                            ? [...v.product_ids, p.id]
                            : v.product_ids.filter((id: number) => id !== p.id),
                        )
                      }
                    />
                    {p.name}
                  </label>
                ))}
              </div>
            </label>
            {select("shipment_id", "Поставка", [
              { id: "", name: "Не относится" },
              ...data.shipments.map((s) => ({ id: s.id, name: s.number })),
            ])}
          </details>
          <label>
            Чек / документ
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp,application/pdf"
              onChange={(e) => setFile(e.target.files?.[0])}
            />
            <small>Фото, скриншот или PDF, до 10 МБ</small>
          </label>
        </>
      )}
      {kind === "settings" && (
        <>
          {field(
            "tax_bps",
            "Налог Ozon и Яндекса, в сотых долях процента",
            "number",
            true,
            "600 = 6%. Показан отдельно от прибыли. Авито исключено из расчета.",
          )}
          <p className="muted">Оценка по оплате покупателей и денежным доплатам из API. Баллы за скидки и старые товары не включаются.</p>
          <h3>Планирование закупок</h3>
          {field("safety_days", "Страховой запас, дней", "number", true,
            "От 0 до 365. При нестабильных сроках доставки добавим запас на задержку.")}
          <label className="check">
            <input type="checkbox" checked={v.planning_alerts}
              onChange={(e) => set("planning_alerts", e.target.checked)} />
            Сообщать владельцу в Telegram о росте спроса, дефиците и сроках закупки
          </label>
          {field(
            "timezone",
            "Часовой пояс бизнеса",
            "text",
            true,
            "Например, Europe/Moscow или Asia/Sakhalin",
          )}
        </>
      )}
      {kind === "user" && (
        <>
          {field("name", "Имя")}
          {field("telegram_id", "Telegram user ID", "number")}
          {select("role", "Роль", [
            { id: "user", name: "Пользователь" },
            { id: "admin", name: "Администратор" },
          ])}
          <label className="check">
            <input
              type="checkbox"
              checked={v.active}
              onChange={(e) => set("active", e.target.checked)}
            />
            Доступ разрешен
          </label>
        </>
      )}
      {kind === "fee" && (
        <>
          {select("kind", "Тип начисления", [
            { id: "logistics", name: "Логистика" },
            { id: "commission", name: "Комиссия" },
            { id: "promotion", name: "Продвижение" },
            { id: "other", name: "Другое" },
            { id: "fee_refund", name: "Возмещение удержаний" },
          ])}
          {field("amount", "Сумма, ₽", "number")}
          <p className="notice">
            Это начисление в экономике, не движение денег. Не добавляйте
            удержания, уже вычтенные из фактического дохода Авито.
          </p>
        </>
      )}
      {kind === "refund" && (
        <>
          {field("amount", "Фактически возвращено денег, ₽", "number")}
          {field("date", "Дата списания", "datetime-local")}
        </>
      )}
      <button
        className="primary submit"
        type="submit"
        disabled={busy}
      >
        {busy
          ? "Сохраняю…"
          : kind === "receive"
            ? "Принять поставку"
            : kind === "inventory"
              ? "Подтвердить инвентаризацию"
              : "Сохранить"}
      </button>
    </form>
  );
}
