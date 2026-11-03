import {useState} from "react";
import {api, command, iso, Row, today} from "./api";

function amount(value?: Row) {
  if (value?.value == null) return "не передана";
  return [String(value.value).replace(".", ","), value.currency_code].filter(Boolean).join(" ");
}

export function PostingFinance({posting}: {posting?: string}) {
  const [number, setNumber] = useState(posting || "");
  const [result, setResult] = useState<Row>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true); setError(""); setResult(undefined);
    try {
      setResult(await api("/integrations/ozon/diagnostic", {method:"POST",
        body:JSON.stringify({kind:"finance", number:number.trim()})}));
    } catch (e) {setError((e as Error).message);}
    finally {setBusy(false);}
  }
  return <section>
    {!posting && <label>Номер отправления Ozon<input value={number} disabled={busy}
      onChange={e=>{setNumber(e.target.value); setResult(undefined); setError("");}} placeholder="05979851-0817-1"/></label>}
    <button className="secondary" disabled={busy || !number.trim()} onClick={load}>{busy ? "Загружаю отчет…" : "Показать начисления Ozon"}</button>
    {error && <p role="alert" className="error">{error}</p>}
    {result && <div aria-live="polite"><b>Отправление {result.number}</b>
      {Object.entries(result.origin ?? {}).map(([sku, value])=>{
        const line = value as Row;
        return <p key={sku}>{line.product ?? "Товар вне учета"} · SKU {sku} ·
          {line.product ? ` старых ${line.old}, из учетных партий ${line.new}` : ` ${line.qty} шт.`}</p>;
      })}
      {result.rows.length === 0 && <p>Ozon вернул пустой список начислений.</p>}
      {result.rows.map((r:Row,i:number)=><article className="line-block" key={i}>
        <b>{r.name || (r.type_id != null ? "Тип операции № " + r.type_id : "Операция без названия")}</b>
        <small>{r.accrual_date} · {r.sku ? "SKU "+r.sku : "Без SKU"}</small>
        <p>Начислено по операции · {amount(r.accrued)}</p>
        {r.seller_price?.value != null && <small>Цена продавца · {amount(r.seller_price)}</small>}
      </article>)}
    </div>}
  </section>;
}

export function OpeningDraft({product, saved}: {product:Row, saved?:Row}) {
  const localTime = saved && new Date(saved.as_of);
  const [date,setDate] = useState(localTime ? new Date(localTime.getTime()-localTime.getTimezoneOffset()*60000).toISOString().slice(0,16) : today());
  const [fbs,setFbs] = useState(String(saved?.fbs ?? ""));
  const [fbo,setFbo] = useState(String(saved?.fbo ?? ""));
  const [status,setStatus] = useState("");
  const [busy,setBusy] = useState(false);
  return <details><summary>{product.name}</summary><form onSubmit={async e=>{
    e.preventDefault(); setBusy(true); setStatus("");
    try {await command("ozon.opening.save",{product_id:product.id, as_of:iso(date), fbs, fbo}); setStatus("Черновик сохранен");}
    catch(e){setStatus((e as Error).message);} finally {setBusy(false);}
  }} onChange={()=>setStatus("")}>
    <label>Дата и время сверки<input required type="datetime-local" value={date} onChange={e=>setDate(e.target.value)}/></label>
    <label>Старые сумки у вас, шт.<input required type="number" min="0" value={fbs} onChange={e=>setFbs(e.target.value)}/></label>
    <label>Старые сумки на складе Ozon, шт.<input required type="number" min="0" value={fbo} onChange={e=>setFbo(e.target.value)}/></label>
    <button className="secondary" disabled={busy}>Сохранить черновик</button><small role="status">{status}</small>
  </form></details>;
}
