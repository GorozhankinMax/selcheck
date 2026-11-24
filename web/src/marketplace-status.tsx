import {Row,command} from "./api";
import {useState} from "react";

function StockCorrection({product,reload}:{product:Row;reload:()=>Promise<void>}) {
  const [editing,setEditing]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const [expected,setExpected]=useState(0);
  if(!editing)return <button className="text-button" onClick={()=>{setExpected(product.shared_own.quantity);setEditing(true);}}>Уточнить остаток</button>;
  return <form className="form" onSubmit={async e=>{
    e.preventDefault();const quantity=Number(new FormData(e.currentTarget).get("quantity"));
    setBusy(true);setError("");
    try {await command("legacy.stock.set",{product_id:product.id,quantity,expected});await reload();setEditing(false);}
    catch(e){setError((e as Error).message);await reload();}
    finally{setBusy(false);}
  }}><label>Фактический доступный старый остаток, шт.<input name="quantity" type="number" min="0" step="1" required defaultValue={expected}/></label>
    <small>Общий для Ozon и Яндекса. Заменяет текущее количество; прошлые заказы не меняет.</small>
    {error&&<p className="error" role="alert">{error}</p>}
    <button className="primary" disabled={busy}>Сохранить остаток</button><button type="button" disabled={busy} onClick={()=>setEditing(false)}>Отмена</button>
  </form>;
}

const states:Record<string,string>={awaiting_packaging:"Ожидает сборки",awaiting_deliver:"Ожидает отгрузки",delivering:"В доставке",delivered:"Доставлен",cancelled:"Отменен"};
export function MarketplaceStatus({products,orders,warehouse,reload}:{products:Row[];orders:Row[];warehouse:string;reload?:()=>Promise<void>}) {
  return <div className="marketplace-status">
    <section><h3>Старые остатки</h3><p className="muted">Свой склад — общий для Ozon и Яндекса. Количество уменьшается уже при обработке заказа.</p>
      {products.map(p=><div className="legacy-stock-row" key={p.id}><b>{p.name}</b>
        <div className="detail-line"><span>Свой склад</span><strong>{p.shared_own?.quantity??p.stock?.fbs??"—"} шт.</strong></div>
        {p.shared_own&&<small className="muted">При запуске: {p.shared_own.initial} шт.</small>}
        {p.shared_own&&reload&&<StockCorrection product={p} reload={reload}/>}
        {warehouse&&<div className="detail-line"><span>{warehouse}</span><strong>{p.stock?.fbo??0} шт.</strong></div>}
      </div>)}
    </section>
    <section><h3>Последние заказы</h3><p className="muted">Последние 20 загруженных заказов, включая старые товары.</p>
      {!orders.length&&<p className="muted">Заказы еще не загружены. Проверьте синхронизацию ниже.</p>}
      {orders.map(o=><article className="marketplace-order" key={o.number}>
        <div className="detail-line"><b>№ {o.number}</b><span className="muted">{o.scheme?.toUpperCase()}</span></div>
        <small>{states[o.status]||o.status}{o.date?" · "+new Date(o.date).toLocaleString("ru-RU"):""}</small>
        {o.items.map((i:Row,index:number)=><div className="marketplace-order-item" key={index}>
          <b>{i.name} · {i.quantity} шт.</b>
          {i.old===null?<p className="muted">{o.processed?"Товар не связан с каталогом":"Ожидает обработки — остаток еще не списан"}</p>:
            <p><span>Старые: {i.old}</span><span>Новые: {i.new}</span></p>}
          {i.returned_old>0&&<small>Возвращено старых: {i.returned_old} шт.</small>}
          {i.released&&<small>Резерв отменен, остаток восстановлен</small>}
        </div>)}
      </article>)}
    </section>
  </div>;
}
