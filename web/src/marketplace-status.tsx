import {Row} from "./api";

const states:Record<string,string>={awaiting_packaging:"Ожидает сборки",awaiting_deliver:"Ожидает отгрузки",delivering:"В доставке",delivered:"Доставлен",cancelled:"Отменен"};
export function MarketplaceStatus({products,orders,warehouse}:{products:Row[];orders:Row[];warehouse:string}) {
  return <div className="marketplace-status">
    <section><h3>Старые остатки</h3><p className="muted">Свой склад — общий для Ozon и Яндекса. Количество уменьшается уже при обработке заказа.</p>
      {products.map(p=><div className="legacy-stock-row" key={p.id}><b>{p.name}</b>
        <div className="detail-line"><span>Свой склад</span><strong>{p.shared_own?.quantity??p.stock?.fbs??"—"} шт.</strong></div>
        {p.shared_own&&<small className="muted">При запуске: {p.shared_own.initial} шт.</small>}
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
