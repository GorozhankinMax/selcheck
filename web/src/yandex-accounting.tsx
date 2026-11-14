import {useEffect,useState} from "react";
import {api,command,Row,rub,today,iso} from "./api";

function Opening({shop,product,run,busy}:{shop:Row;product:Row;run:(work:()=>Promise<unknown>)=>Promise<void>;busy:boolean}) {
  const initial=product.opening;
  const [when,setWhen]=useState(initial?.as_of ? new Date(new Date(initial.as_of).getTime()-new Date(initial.as_of).getTimezoneOffset()*60000).toISOString().slice(0,16):today());
  const [fbs,setFbs]=useState(String(initial?.fbs??0)),[fby,setFby]=useState(String(initial?.fbo??0));
  return <details className="line-block"><summary>{product.name}{initial?" · остатки сохранены":" · заполните остатки"}</summary>
    {shop.active?<p>Старый остаток: свой склад {product.stock?.fbs??0} шт., Маркет {product.stock?.fbo??0} шт.</p>:<>
      <label>Дата и время начала учета<input type="datetime-local" value={when} onChange={e=>setWhen(e.target.value)}/></label>
      <label>Старые товары для продаж этого магазина со своего склада<input type="number" min="0" step="1" value={fbs} onChange={e=>setFbs(e.target.value)}/></label>
      {shop.model!=="FBS"&&<label>Старые товары на складе Маркета<input type="number" min="0" step="1" value={fby} onChange={e=>setFby(e.target.value)}/></label>}
      <button className="secondary full" disabled={busy||!when} onClick={()=>run(()=>command("yandex.opening.save",{campaign:shop.campaign,product_id:product.id,as_of:iso(when),fbs:Number(fbs),fbo:shop.model==="FBS"?0:Number(fby)}))}>Сохранить начальные остатки</button>
    </>}
  </details>;
}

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
  const [confirmed,setConfirmed]=useState(false);
  const [pointsMonth,setPointsMonth]=useState(new Date().toISOString().slice(0,7));
  const [pointsMessage,setPointsMessage]=useState("");
  return <section className="delivery-extras"><h3>{shop.name} · {shop.model}</h3>
    <p>{shop.active?"Автоматический учет включен":"Подготовка к запуску — рабочий учет выключен"}</p>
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
    {!shop.active&&<p className="muted">Введите только старые доступные товары, выделенные для этого магазина. Новую поставку и возвраты в пути сюда не включайте. Не дублируйте один остаток в разных магазинах.</p>}
    {shop.products.map((p:Row)=><Opening key={p.id} shop={shop} product={p} run={run} busy={busy}/>)}
    {!shop.active&&<><label className="check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/><span>Старые остатки и дата начала указаны верно. Начать рабочий учет.</span></label>
      <button className="full" disabled={busy||!confirmed||!shop.products.length} onClick={()=>run(()=>command("yandex.start",{campaign:shop.campaign,confirmed:true}))}>Начать учет Яндекса</button></>}
    {shop.active&&<><p className="muted">Проверка каждые 5 минут. Финансовый отчет загружается отдельно после готовности. Поздние операции обновляют суммы. Выплата в банк не создается автоматически.</p>
      <p>Последняя синхронизация: {shop.progress?.at?new Date(shop.progress.at).toLocaleString("ru-RU"):"ожидается"}</p>
      <p>Вне рабочей экономики: {rub(shop.progress?.excluded)}</p>
      {shop.progress?.report_waiting&&<p>Ожидается финансовый отчет Яндекса.</p>}
      {shop.progress?.error&&<p className="error" role="alert">{shop.progress.error}</p>}
      <details><summary>Требуют сверки: {(shop.progress?.issues?.length??0)+(shop.progress?.pending?.length??0)}</summary>
        {[...(shop.progress?.issues??[]),...(shop.progress?.pending??[])].map((r:Row,i:number)=><Review key={r.ref+"/"+i} row={r} shop={shop} run={run} busy={busy}/>)}</details>
    </>}
  </section>;
}

export function YandexAccounting({refresh=0}:{refresh?:number}) {
  const [data,setData]=useState<Row>({shops:[]}),[busy,setBusy]=useState(false),[error,setError]=useState("");
  async function reload(){setData(await api("/integrations/yandex/accounting"));}
  useEffect(()=>{let active=true;api("/integrations/yandex/accounting").then(r=>{if(active)setData(r);}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[refresh]);
  async function run(work:()=>Promise<unknown>){setBusy(true);setError("");try{await work();await reload();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <div>{error&&<p className="error" role="alert">{error}</p>}
    <button className="secondary full" disabled={busy} onClick={()=>run(reload)}>Обновить состояние учета Яндекса</button>
    {data.shops.map((s:Row)=><Shop key={s.campaign} shop={s} run={run} busy={busy}/>)}
    {data.shops.some((s:Row)=>s.active)&&<button className="secondary full" disabled={busy||data.busy} onClick={()=>run(()=>api("/integrations/yandex/sync",{method:"POST"}))}>Запустить синхронизацию</button>}
  </div>;
}
