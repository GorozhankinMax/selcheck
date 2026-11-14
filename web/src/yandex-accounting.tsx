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
      <label>Старые товары на складе Маркета<input type="number" min="0" step="1" value={fby} onChange={e=>setFby(e.target.value)}/></label>
      <button className="secondary full" disabled={busy||!when} onClick={()=>run(()=>command("yandex.opening.save",{campaign:shop.campaign,product_id:product.id,as_of:iso(when),fbs:Number(fbs),fbo:Number(fby)}))}>Сохранить начальные остатки</button>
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
  const [number,setNumber]=useState("");
  const [from,setFrom]=useState(new Date(Date.now()-7*86400000).toISOString().slice(0,10));
  const [to,setTo]=useState(new Date().toISOString().slice(0,10)),[confirmed,setConfirmed]=useState(false);
  const [message,setMessage]=useState("");
  const [pointsMonth,setPointsMonth]=useState(new Date().toISOString().slice(0,7));
  const [pointsMessage,setPointsMessage]=useState("");
  return <section className="delivery-extras"><h3>{shop.name} · {shop.model}</h3>
    <p>{shop.active?"Автоматический учет включен":"Подготовка к запуску — рабочий учет выключен"}</p>
    <details><summary>Проверить заказы, возвраты и деньги</summary>
      <label>Номер заказа (необязательно)<input inputMode="numeric" value={number} onChange={e=>setNumber(e.target.value)}/></label>
      <label>Период начислений: с<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>По<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <button className="secondary full" disabled={busy} onClick={()=>run(async()=>{const r=await api("/integrations/yandex/check",{method:"POST",body:JSON.stringify({campaign:shop.campaign,number:number?Number(number):null,start:from,end:to})});setMessage(r.waiting?"Отчет формируется. Через минуту нажмите эту кнопку снова.":"Отчет получен. Сверьте суммы с кабинетом Яндекса.");})}>Получить / проверить отчет</button>
      {message&&<p role="status">{message}</p>}
      {shop.preview&&<><p>Заказов: {shop.preview.orders?.length??0}. Позиций возвратов: {shop.preview.returns?.length??0}.</p>
        {shop.preview.orders?.map((o:Row)=><div key={o.number} className="line-block"><b>{o.number} · {o.status}</b>{o.items.map((i:Row)=><p key={i.offer}>{i.offer} · {i.quantity} шт.</p>)}</div>)}
        {shop.preview.charges&&<><b>Сальдо распознанных операций: {rub(shop.preview.charges.reduce((n:number,r:Row)=>n+(r.minor??0),0))}</b>
          {shop.preview.financial_summary&&<div className="line-block">
            <div className="detail-line"><span>Денежные начисления и возвраты</span><b>{rub(shop.preview.financial_summary.money??0)}</b></div>
            <div className="detail-line"><span>Услуги и корректировки</span><b>{rub(shop.preview.financial_summary.services??0)}</b></div>
            <div className="detail-line"><span>Баллы: начисление минус использование и возвраты</span><b>{rub(shop.preview.financial_summary.points??0)}</b></div>
            <details><summary>Движение баллов</summary>
              <div className="detail-line"><span>Начислено</span><b>{rub(shop.preview.financial_summary.points_accrued??0)}</b></div>
              <div className="detail-line"><span>Использовано</span><b>{rub(shop.preview.financial_summary.points_spent??0)}</b></div>
              <div className="detail-line"><span>Возвраты и восстановление</span><b>{rub(shop.preview.financial_summary.points_returned??0)}</b></div>
              <p className="muted">Движение по выбранным операциям, не общий баланс баллов кабинета. Денежная премия после закрытия месяца проверяется отдельно.</p>
            </details>
          </div>}
          <p>Результат по полученным операциям, до себестоимости. Баллы не означают перевод денег на счет. Поздние удержания могут изменить результат.</p>
          {shop.preview.charges.some((r:Row)=>r.minor==null)&&<p role="alert">Расчет неполный: есть нераспознанные операции.</p>}
          <details><summary>Все начисления и списания · {shop.preview.charges.length}</summary>{shop.preview.charges.map((r:Row,i:number)=><div className="detail-line" key={i}><span>{r.number} · {r.label}<small>{r.date}</small></span><b>{r.minor===null?r.message:rub(r.minor)}</b></div>)}</details></>}
        {shop.preview.settlements?.length>0&&<details className="line-block"><summary>Платежные поручения отчета</summary>
          <p className="muted">Поручение может включать несколько заказов и магазинов. Его сумма показана один раз и не прибавляется к доходу заказа. Статус удержания не означает перевод в банк.</p>
          {shop.preview.settlements.map((p:Row)=><div className="line-block" key={p.date+"/"+p.number}>
            <div className="detail-line"><span>№ {p.number}<small>{p.date}</small></span><b>{p.conflict?"Требует сверки":rub(p.minor)}</b></div>
            <p className="muted">{p.statuses.join(" · ")}</p>
          </div>)}
        </details>}
      </>}
    </details>
    <details className="line-block"><summary>Баллы и общие расходы кабинета</summary>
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
    </details>
    {!shop.products.length&&<p>Свяжите товары с Яндексом в карточках товаров и обновите этот раздел.</p>}
    {!shop.active&&<p className="muted">Введите только старые доступные товары, выделенные для этого магазина. Новую поставку и возвраты в пути сюда не включайте. Не дублируйте один остаток в разных магазинах.</p>}
    {shop.products.map((p:Row)=><Opening key={p.id} shop={shop} product={p} run={run} busy={busy}/>)}
    {!shop.active&&<><label className="check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/><span>Связи, даты, остатки и финансовый пример сверены. Начать рабочий учет.</span></label>
      {!shop.checked?.recognized&&<p className="muted">Перед запуском нужен отчет с распознанными начислениями по реальному заказу.</p>}
      <button className="full" disabled={busy||!confirmed||!shop.checked?.recognized||!shop.products.length} onClick={()=>run(()=>command("yandex.start",{campaign:shop.campaign,confirmed:true}))}>Начать учет Яндекса</button></>}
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
