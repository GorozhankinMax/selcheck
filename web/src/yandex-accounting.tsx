import {MarketplaceStatus} from "./marketplace-status";
import {useEffect,useState} from "react";
import {api,command,Row,rub,today,iso} from "./api";

function Review({row,shop,run,busy}:{row:Row;shop:Row;run:(work:()=>Promise<unknown>)=>Promise<void>;busy:boolean}) {
  const [target,setTarget]=useState(""),[dest,setDest]=useState(""),[old,setOld]=useState("");
  const [when,setWhen]=useState(today());
  return <div className="line-block"><b>{row.number||row.ref}</b><p>{row.message}</p>
    {row.return?<><label>Фактически принят<input type="datetime-local" value={when} onChange={e=>setWhen(e.target.value)}/></label>
      <label>Куда принят<select value={dest} onChange={e=>setDest(e.target.value)}><option value="">Выберите</option><option value="fbs">Свой склад</option>{shop.model!=="FBS"&&<option value="fbo">Склад Маркета</option>}<option value="defect">Брак</option></select></label>
      <label>Старых единиц (необязательно; автоматически возвращаются сначала новые)<input type="number" min="0" value={old} onChange={e=>setOld(e.target.value)}/></label>
      <button disabled={busy||!dest} onClick={()=>run(()=>command("yandex.resolve",{campaign:shop.campaign,kind:"return",ref:row.ref,destination:dest,date:iso(when),old_qty:old}))}>Подтвердить фактический прием</button></>:
      row.minor!==undefined&&row.minor!==null?<><p>{row.label} · {rub(row.minor)}</p><label>Назначение всей суммы<select value={target} onChange={e=>setTarget(e.target.value)}>
        <option value="">Выберите после сверки</option><option value="outside">Старая партия / вне рабочего учета</option>
        {shop.orders.map((o:Row)=><option key={o.id} value={o.id}>{o.external}</option>)}</select></label>
        <button disabled={busy||!target} onClick={()=>run(()=>command("yandex.resolve",{campaign:shop.campaign,kind:"fee",ref:row.ref,order_id:target}))}>Отнести строку целиком</button></>:null}
  </div>;
}

function Shop({shop,run,busy}:{shop:Row;run:(work:()=>Promise<unknown>)=>Promise<void>;busy:boolean}) {
  const [pointsMonth,setPointsMonth]=useState(new Date().toISOString().slice(0,7));
  const [pointsMessage,setPointsMessage]=useState("");
  return <section className="delivery-extras"><h3>{shop.name} · {shop.model}</h3>
    {shop.active&&<><p>Автоматический учет включен</p><MarketplaceStatus products={shop.products} orders={shop.recent_orders??[]} warehouse={shop.model==="FBS"?"":"Склад Маркета"} reload={()=>run(async()=>{})}/></>}
    {shop.active&&<details className="line-block"><summary>Баллы и общие расходы кабинета</summary>
      <label>Месяц<input type="month" value={pointsMonth} onChange={e=>setPointsMonth(e.target.value)}/></label>
      <button className="secondary full" disabled={busy||!pointsMonth} onClick={()=>run(async()=>{
        const r=await api('/integrations/yandex/points',{method:'POST',body:JSON.stringify({campaign:shop.campaign,month:pointsMonth})});
        setPointsMessage(r.waiting?'Отчет формируется. Повторите проверку через минуту.':'Месячный отчет получен.');
      })}>Получить / проверить баллы</button>
      {pointsMessage&&<p role="status">{pointsMessage}</p>}
      <p className="muted">Данные всего кабинета, включая старые продажи. Они не прибавляются повторно к доходу заказов. Общие списания требуют отделения старого периода перед включением в рабочие расходы.</p>
      {shop.points_reports?.filter((r:Row)=>r.month===pointsMonth).map((r:Row)=><div key={r.month}>
        <div className="detail-line"><span>Сальдо операций баллов</span><b>{rub(r.summary.net??0)}</b></div>
        <div className="detail-line"><span>Операции без номера заказа</span><b>{rub(r.general_minor)}</b></div>
        <details><summary>Расшифровка общих операций · {r.general.length}</summary>
          {r.general.map((v:Row,i:number)=><div className="detail-line" key={i}><span>{v.service||v.label}<small>{v.date}</small></span><b>{rub(v.minor)}</b></div>)}
        </details>
      </div>)}
    </details>}
    {!shop.products.length&&<p>Свяжите товары с Яндексом в карточках товаров и обновите этот раздел.</p>}
    {!shop.active&&<form onSubmit={e=>{
      e.preventDefault(); const form=new FormData(e.currentTarget);
      run(async()=>{
        const as_of=new Date().toISOString();
        for(const p of shop.products) {
          await command("yandex.opening.save",{campaign:shop.campaign,product_id:p.id,as_of,
            fbs:p.shared_own?.quantity??Number(form.get("fbs_"+p.id)),fbo:shop.model==="FBS"?0:Number(form.get("fbo_"+p.id))});
        }
        await command("yandex.start",{campaign:shop.campaign,confirmed:true});
      });
    }}>
      <p className="muted">Все старые товары на вашем складе — общий остаток для Ozon и всех магазинов Яндекса. Вводится один раз. Если их нет, укажите 0.</p>
      {shop.products.map((p:Row)=><div key={p.id}>
        {p.shared_own ? <p className="muted">{p.name}: общий старый остаток — {p.shared_own.quantity} шт. Уже учтен, повторно вводить не нужно.</p> : <label>{p.name} — у вас, шт.<input name={"fbs_"+p.id} type="number" inputMode="numeric" min="0" step="1" required disabled={busy} defaultValue={p.opening?.fbs??""}/></label>}
        {shop.model!=="FBS"&&<label>{p.name} — на складе Маркета, шт.<input name={"fbo_"+p.id} type="number" inputMode="numeric" min="0" step="1" required disabled={busy} defaultValue={p.opening?.fbo??""}/></label>}
      </div>)}
      <button className="primary full" disabled={busy||!shop.products.length}>{busy?"Запускаю…":"Сохранить остатки и начать учет"}</button>
    </form>}
    {shop.active&&<><p className="muted">Проверка каждые 5 минут. Финансовый отчет загружается отдельно после готовности. Поздние операции обновляют суммы. Выплата в банк не создается автоматически.</p>
      <p>Последняя синхронизация: {shop.progress?.at?new Date(shop.progress.at).toLocaleString("ru-RU"):"ожидается"}</p>
      <p>Вне рабочей экономики: {rub(shop.progress?.excluded)}</p>
      {shop.progress?.report_waiting&&<p>Ожидается финансовый отчет Яндекса.</p>}
      {shop.progress?.error&&<p className="error" role="alert">{shop.progress.error}</p>}
      {shop.progress?.finance_error&&<p className="error" role="alert">Финансы: {shop.progress.finance_error}. Заказы обрабатываются независимо.</p>}
      <details><summary>Требуют сверки: {(shop.progress?.issues?.length??0)+(shop.progress?.pending?.length??0)}</summary>
        {[...(shop.progress?.issues??[]),...(shop.progress?.pending??[])].map((r:Row,i:number)=><Review key={r.ref+"/"+i} row={r} shop={shop} run={run} busy={busy}/>)}</details>
    </>}
  </section>;
}

export function YandexAccounting({refresh=0}:{refresh?:number}) {
  const [selected,setSelected]=useState("");
  const [loaded,setLoaded]=useState(false);
  const [data,setData]=useState<Row>({shops:[]}),[busy,setBusy]=useState(false),[error,setError]=useState("");
  async function reload(){setData(await api("/integrations/yandex/accounting"));}
  useEffect(()=>{
    let active=true;
    const poll=()=>api("/integrations/yandex/accounting").then(r=>{if(active){setData(r);setLoaded(true);}}).catch(e=>{if(active)setError(e.message);});
    poll();
    api("/integrations/yandex/shops/refresh",{method:"POST"})
      .then(()=>{if(active)return poll();})
      .catch(e=>{if(active)setError("Не удалось обновить список магазинов: "+e.message);});
    const timer=setInterval(poll,15000);
    return()=>{active=false;clearInterval(timer);};
  },[refresh]);
  async function run(work:()=>Promise<unknown>){setBusy(true);setError("");try{await work();await reload();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <div>{error&&<p className="error" role="alert">{error}</p>}
    <h3>Учет Яндекс Маркета</h3>
    {!loaded&&!error&&<p role="status">Загрузка…</p>}
    {loaded&&!data.shops.length&&<p>Нет подключенных магазинов Яндекса.</p>}
    {data.shops.length>1&&<label>Магазин<select disabled={busy} value={selected||String(data.shops[0].campaign)} onChange={e=>setSelected(e.target.value)}>
      {data.shops.map((s:Row)=><option key={s.campaign} value={String(s.campaign)}>{s.name}{s.active?" · учет включен":""}</option>)}
    </select></label>}
    {data.shops.filter((s:Row)=>String(s.campaign)===(selected||String(data.shops[0]?.campaign))).map((s:Row)=><Shop key={s.campaign} shop={s} run={run} busy={busy}/>)}
    {data.shops.some((s:Row)=>s.active)&&<button className="secondary full" disabled={busy||data.busy} onClick={()=>run(()=>api("/integrations/yandex/sync",{method:"POST"}))}>{busy||data.busy?"Синхронизация…":"Запустить синхронизацию"}</button>}
  </div>;
}
