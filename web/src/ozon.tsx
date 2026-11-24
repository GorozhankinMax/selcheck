import {MarketplaceStatus} from "./marketplace-status";
import {useEffect, useState} from "react";
import {api, command, rub, Row} from "./api";
export function OzonConnection({products, settings}: {products:Row[], settings:Row}) {
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [accounting,setAccounting]=useState<Row>();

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
  return <section>
    <h3>Учет Ozon</h3>
    {error && <p className="error" role="alert">{error}</p>}
    {!accounting && !error && <p role="status">Загрузка…</p>}
    {accounting && !accounting.active && <form onSubmit={e=>{
      e.preventDefault(); const form=new FormData(e.currentTarget);
      update(async()=>{
        for(const p of products.filter(p=>p.ozon_links?.length)) {
          await command("ozon.opening.save",{product_id:p.id,as_of:new Date().toISOString(),fbs:accounting.shared_own?.[p.id]?.quantity??Number(form.get(String(p.id))),fbo:0});
        }
        await command("ozon.start",{});
      });
    }}>
      <p className="muted">Все старые товары на вашем складе — общий остаток для Ozon и Яндекса. Вводится один раз. Если их нет, укажите 0. FBO загрузится отдельно.</p>
      {products.filter(p=>p.ozon_links?.length).map(p=>accounting.shared_own?.[p.id] ?
        <p className="muted" key={p.id}>{p.name}: общий старый остаток — {accounting.shared_own[p.id].quantity} шт. Уже учтен, повторно вводить не нужно.</p> : <label key={p.id}>{p.name}, шт.
        <input name={String(p.id)} type="number" inputMode="numeric" min="0" step="1" required disabled={busy}
          defaultValue={settings["ozon_opening_"+p.ozon_links[0].client_id+"_"+p.id]?.fbs??""}/>
      </label>)}
      {!products.some(p=>p.ozon_links?.length)&&<p>Сначала свяжите товары с Ozon в карточках товаров.</p>}
      <button className="primary full" disabled={busy||!products.some(p=>p.ozon_links?.length)}>{busy?"Запускаю…":"Сохранить остатки и начать учет"}</button>
    </form>}
    {accounting?.active && <section className="delivery-extras"><h3>Учет Ozon включен</h3>
      <MarketplaceStatus products={products.filter(p=>accounting.stock[p.id]).map(p=>({...p,stock:accounting.stock[p.id],shared_own:accounting.shared_own?.[p.id]}))} orders={accounting.recent_orders??[]} warehouse="FBO Ozon" reload={async()=>setAccounting(await api(statusPath))}/>
      <p>Проверка каждые 5 минут. Последняя загрузка · {accounting.progress.at ? new Date(accounting.progress.at).toLocaleString("ru-RU") : "ожидается"}</p>
      <p>Начисления вне новой партии · {rub(accounting.progress.excluded || 0)}</p>
      {accounting.error && <p role="alert">{accounting.error}</p>}
      {accounting.progress.finance_error && <p className="error" role="alert">{accounting.progress.finance_error}</p>}
      <details><summary>Общие начисления и расходы Ozon</summary><p className="muted">Включены один раз в общий результат, без распределения по товарам. День начала учета остается на сверке.</p>
        {(accounting.progress.general??[]).map((f:Row,i:number)=><p key={i}>{f.date} · {f.number||f.type} · {rub(f.minor)}</p>)}
      </details>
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
            update(()=>command("ozon.fee.resolve",{ref:f.ref,order_id:v.get("order")}));}}>
            <label>Куда отнести всю строку<select name="order" required defaultValue=""><option value="" disabled>Выберите назначение</option><option value="outside">Вне учета</option>{accounting.orders.map((o:Row)=><option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
            <button disabled={busy}>Подтвердить строку</button></form>}</article>)}</details>
    </section>}
  </section>;
}
