import {OzonDiagnostic} from "./ozon-diagnostic";
import {useEffect, useState} from "react";
import {api, command, rub, Row} from "./api";
import {PostingFinance, OpeningDraft} from "./ozon-finance";
export function OzonConnection({products, settings}: {products:Row[], settings:Row}) {
  const [result,setResult]=useState<Row>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [accounting,setAccounting]=useState<Row>();
  const [confirmed,setConfirmed]=useState(false);
  const [checks,setChecks]=useState<Row[]>([]);
  const [example,setExample]=useState<Row>();
  const [searchStatus,setSearchStatus]=useState("");
  async function findExample() {
    setBusy(true);setError("");setExample(undefined);
    let checked=0;
    try {
      for(let window=0;window<13;window++){
        setSearchStatus(`Проверяю период ${window+1} из 13. Просмотрено отправлений: ${checked}`);
        const r=await api("/integrations/ozon/multi-unit?window="+window);
        checked+=r.checked;
        if(r.number){setExample(r);setSearchStatus("");return;}
      }
      setSearchStatus(`За 364 дня проверено отправлений: ${checked}. Пример с начислениями по связанному SKU не найден.`);
    }catch(e){setError((e as Error).message);setSearchStatus("Поиск не завершен");}
    finally{setBusy(false);}
  }
  const statusPath = "/integrations/ozon/accounting";
  useEffect(()=>{
    let mounted=true;
    const refresh=()=>api(statusPath).then(r=>{if(mounted)setAccounting(r);})
      .catch(e=>{if(mounted)setError(e.message);});
    refresh();
    const timer=setInterval(refresh,60000);
    return ()=>{mounted=false;clearInterval(timer);};
  },[]);
  async function update(action:()=>Promise<unknown>) {
    setBusy(true);setError("");
    try {await action();setAccounting(await api(statusPath));}
    catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  }
  async function check() {
    setBusy(true);setError("");setResult(undefined);
    try {setResult(await api("/integrations/ozon/preview"));}
    catch(e) {setError(e instanceof Error ? e.message : "Ошибка подключения");}
    finally {setBusy(false);}
  }
  return <section>
    <h3>Ozon — проверка доступа</h3>
    <p className="muted">Просмотр каталога. Заказы, остатки и деньги в SelCheck не изменяются.</p>
    <button className="secondary full" disabled={busy} onClick={check}>{busy ? "Проверяю…" : "Проверить подключение Ozon"}</button>
    {error && <p className="error" role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>Доступ подтвержден. Получено товаров: {result.items.length}{result.total != null ? ` из ${result.total}` : ""}.</p>
      {result.limited && <p className="muted">Предпросмотр ограничен первыми 100 товарами.</p>}
      <details><summary>Артикулы Ozon</summary>{result.items.map((i: Row)=><div className="detail-line" key={i.product_id}><span>{i.offer_id}</span><small>ID {i.product_id}</small></div>)}</details>
    </div>}
    <section className="delivery-extras"><h3>Начисления по отправлению</h3><PostingFinance/>
      <button disabled={busy} onClick={findExample}>Найти продажу двух одинаковых товаров</button>
      <p role="status">{searchStatus}</p>
      {example && <article><b>{example.scheme.toUpperCase()} {example.number}</b><p>SKU {example.sku} · в отправлении {example.qty} шт.</p>
        {example.rows.map((r:Row,i:number)=><p key={i}>{r.accrual_date} · {r.name || ("Тип "+r.type_id)} · количество {r.quantity ?? "не передано"} · {r.accrued?.value ?? "—"} {r.accrued?.currency_code}</p>)}</article>}
    </section>
    <section className="delivery-extras"><h3>Старый остаток перед запуском</h3>
      <button disabled={busy} onClick={()=>update(async()=>setChecks((await api("/integrations/ozon/readiness",{method:"POST"})).checks))}>Проверить готовность API</button>
      {checks.map(c=><p key={c.name}>{c.name} · {c.result}</p>)}
      <p>Укажите доступные к продаже старые сумки на момент сверки. Возвраты в пути и товары новой поставки сюда не входят.</p>
      {products.filter(p=>p.ozon_links?.length).map(p=>accounting?.stock[p.id] ?
        <p key={p.id}>{p.name} · свой склад {accounting.stock[p.id]?.fbs ?? "—"} · FBO {accounting.stock[p.id]?.fbo ?? "—"}</p> :
        <div key={p.id}><OpeningDraft product={p} saved={settings["ozon_opening_"+p.ozon_links[0].client_id+"_"+p.id]}/>
          {accounting?.active && <button disabled={busy} onClick={()=>update(()=>command("ozon.start",{product_id:p.id}))}>Подтвердить остаток и подключить товар</button>}</div>)}
      {accounting && !accounting.active && <>
        <label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Остатки и даты сверены. Готов начать учет с этих дат.</label>
        <button disabled={busy || !confirmed} onClick={()=>update(()=>command("ozon.start",{}))}>Начать учет Ozon</button>
      </>}
    </section>
    {accounting?.active && <section className="delivery-extras"><h3>Учет Ozon включен</h3>
      <p>Проверка каждые 5 минут. Последняя загрузка · {accounting.progress.at ? new Date(accounting.progress.at).toLocaleString("ru-RU") : "ожидается"}</p>
      <p>Начисления вне новой партии · {rub(accounting.progress.excluded || 0)}</p>
      {accounting.error && <p role="alert">{accounting.error}</p>}
      <button disabled={busy} onClick={()=>update(()=>api("/integrations/ozon/sync",{method:"POST"}))}>Синхронизировать сейчас</button>
      {(accounting.progress.issues ?? []).map((i:Row)=><article className="line-block" key={i.ref}><b>{i.number || i.ref}</b><p>{i.message}</p>
        {i.cancel && <><button disabled={busy} onClick={()=>update(()=>command("ozon.cancel.resolve",{ref:i.ref,after_ship:false}))}>Отмена до отгрузки</button>
          <button disabled={busy} onClick={()=>update(()=>command("ozon.cancel.resolve",{ref:i.ref,after_ship:true}))}>Товар успели отгрузить</button></>}
        {i.return && <form onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);
          update(()=>command("ozon.return.resolve",{ref:i.ref,destination:f.get("destination"),old_qty:f.get("old_qty"),date:new Date(String(f.get("date"))).toISOString()}));}}>
          <label>Подтвержденное место приема<select required name="destination" defaultValue=""><option value="" disabled>Выберите после сверки</option><option value="fbo">На FBO в продажу</option><option value="fbs">На свой склад</option><option value="defect">Брак</option></select></label>
          <label>Старых единиц при смешанном возврате<input name="old_qty" type="number" min="0"/></label>
          <label>Дата фактического приема<input name="date" type="datetime-local" required/></label>
          <button disabled={busy}>Подтвердить для синхронизации</button></form>}</article>)}
      <details><summary>Начисления для сверки · {accounting.progress.pending?.length || 0}</summary>
        {(accounting.progress.pending ?? []).map((f:Row)=><article key={f.ref}><p>{f.date} · {f.number || f.kind} · {f.minor/100} {f.currency}</p>
          {f.currency==="RUB" && <form onSubmit={e=>{e.preventDefault();const v=new FormData(e.currentTarget);
            update(()=>command("ozon.fee.resolve",{ref:f.ref,amount:v.get("amount"),order_id:v.get("order")}));}}>
            <label>Учетная продажа<select name="order"><option value="">Вне учета</option>{accounting.orders.map((o:Row)=><option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
            <label>Сумма для новой партии, ₽ (остаток вне учета)<input name="amount" type="number" min="0" step="0.01" max={Math.abs(f.minor)/100} required/></label>
            <button disabled={busy}>Подтвердить распределение</button></form>}</article>)}</details>
    </section>}
    <OzonDiagnostic/>
  </section>;
}
