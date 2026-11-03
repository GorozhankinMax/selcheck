import {useState} from "react";
import {api, command, iso, rub, Row, today} from "./api";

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
    {number.trim() && <DailyCheck key={number.trim()} number={number.trim()} initial={result?.rows?.[0]}/>}
  </section>;
}

function DailyCheck({number, initial}: {number:string, initial?:Row}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [report,setReport] = useState<Row>();
  return <details><summary>Сверить одну сумку с Excel</summary>
    <p>Проверка по дате начисления для отправления с одной сумкой. Показывает, сколько попало бы в учет новой партии.</p>
    <form key={String(initial?.sku ?? "")} onChange={()=>{setReport(undefined);setError("");}} onSubmit={async e=>{
      e.preventDefault();
      const data=new FormData(e.currentTarget);
      setBusy(true);setError("");setReport(undefined);
      try {
        const r=await api("/integrations/ozon/daily-check",{method:"POST",body:JSON.stringify({
          number, sku:data.get("sku"), day:data.get("day")
        })});
        setReport({...r,expected:Math.round(Number(data.get("expected"))*100)});
      } catch(e){setError((e as Error).message);} finally{setBusy(false);}
    }}>
      <fieldset disabled={busy}>
        <label>Дата начисления<input type="date" name="day" defaultValue={initial?.accrual_date?.slice(0,10)} required/></label>
        <label>SKU Ozon<input name="sku" inputMode="numeric" pattern="[0-9]+" defaultValue={initial?.sku} required/></label>
        <label>Итог в Excel за этот день, ₽<input name="expected" type="number" step="0.01" required/></label>
        <button className="secondary">{busy ? "Запрашиваю начисления…" : "Сравнить с Excel"}</button>
      </fieldset>
    </form>
    {error && <p role="alert">{error}</p>}
    {report && <div role="status">
      <p>В расчет попало: {rub(report.total_minor)} · Excel: {rub(report.expected)}</p>
      <b>{!report.rows.some((r:Row)=>r.included) ? "Подтвержденных строк нет" : report.total_minor===report.expected ? "Итог совпал" : "Разница: "+rub(report.total_minor-report.expected)}</b>
      {report.rows.map((r:Row,i:number)=><p key={i}>{r.number} · {r.type ?? r.kind} · {r.currency==="RUB" ? rub(r.minor) : (r.minor/100)+" "+r.currency} · {r.included ? "Учтено" : "На сверке"}</p>)}
    </div>}
  </details>;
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
