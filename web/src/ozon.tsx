import {useEffect, useState} from "react";
import {api, command, rub, Row} from "./api";
import {OpeningDraft} from "./ozon-finance";
export function OzonConnection({products, settings}: {products:Row[], settings:Row}) {
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [accounting,setAccounting]=useState<Row>();
  const [confirmed,setConfirmed]=useState(false);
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
    <h3>Начало учета Ozon</h3>
    {error && <p className="error" role="alert">{error}</p>}
    <section className="delivery-extras"><h3>Старый остаток перед запуском</h3>
      <p>Укажите старые товары на своем складе, выделенные для Ozon. Новую поставку и возвраты в пути не включайте.</p>
      <p>Доступный остаток FBO загрузится из Ozon автоматически при запуске и один раз будет записан как старый. Учет начинается в момент нажатия кнопки. Возвраты после запуска относятся по исходной продаже.</p>
      {products.filter(p=>p.ozon_links?.length).map(p=>accounting?.stock[p.id] ?
        <p key={p.id}>{p.name} · свой склад {accounting.stock[p.id]?.fbs ?? "—"} · FBO {accounting.stock[p.id]?.fbo ?? "—"}</p> :
        <div key={p.id}><OpeningDraft product={p} saved={settings["ozon_opening_"+p.ozon_links[0].client_id+"_"+p.id]}/>
          {accounting?.active && <button disabled={busy} onClick={()=>update(()=>command("ozon.start",{product_id:p.id}))}>Подтвердить остаток и подключить товар</button>}</div>)}
      {accounting && !accounting.active && <>
        <label><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/> Старые остатки на своем складе указаны. Начать учет сейчас.</label>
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
            update(()=>command("ozon.fee.resolve",{ref:f.ref,order_id:v.get("order")}));}}>
            <label>Куда отнести всю строку<select name="order" required defaultValue=""><option value="" disabled>Выберите назначение</option><option value="outside">Вне учета</option>{accounting.orders.map((o:Row)=><option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
            <button disabled={busy}>Подтвердить строку</button></form>}</article>)}</details>
    </section>}
  </section>;
}
