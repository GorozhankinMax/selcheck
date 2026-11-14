import {useState} from "react";
import {api, command, Row} from "./api";
import {YandexAccounting} from "./yandex-accounting";

export function YandexConnection() {
  const [shops,setShops] = useState<Row[]>();
  const [shopNext,setShopNext] = useState("");
  const [business,setBusiness] = useState<number>();
  const [items,setItems] = useState<Row[]>();
  const [next,setNext] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [refresh,setRefresh] = useState(0);
  async function configure(campaign:number){setBusy(true);setError("");try{await command("yandex.configure",{campaign});setRefresh(n=>n+1);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  async function load(id?:number, cursor="") {
    setBusy(true);setError("");
    if(id && id!==business){setBusiness(id);setItems(undefined);setNext("");}
    if(!id && !cursor){setShops(undefined);setBusiness(undefined);setItems(undefined);setShopNext("");}
    try {
      const params=new URLSearchParams({page_token:cursor});
      if(id)params.set("business_id",String(id));
      const r=await api("/integrations/yandex/preview?"+params);
      if(id){
        setItems(previous=>cursor ? [...(previous || []),...r.items] : r.items);
        setNext(r.next || "");
      }else{
        setShops(previous=>cursor ? [...(previous || []),...r.shops] : r.shops);
        setShopNext(r.next || "");
      }
    }catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  }
  return <section>
    <h3>Начало учета Яндекс Маркета</h3>
    <p className="muted">Укажите старые остатки и подтвердите начало учета. Ключ используется только для чтения данных Маркета.</p>
    <details><summary>Подключить магазин</summary>
    <button className="secondary full" disabled={busy} onClick={()=>load()}>{busy ? "Загружаю…" : "Загрузить магазины"}</button>
    {error && <p role="alert" className="error">{error}</p>}
    {shops && <div role="status"><p>Доступ подтвержден. Загружено магазинов: {shops.length}</p>
      {shops.map(s=><div className="line-block" key={s.id}>
        <b>{s.name} · {s.model}</b>
        <small>Кабинет {s.business_name} · Магазин {s.id}</small>
        {s.availability && s.availability!=="AVAILABLE" && <p>Маркет ограничил API магазина: {s.availability}</p>}
        <button className="secondary" disabled={busy} onClick={()=>load(s.business_id)}>Показать каталог кабинета</button>
        {["FBS","FBY"].includes(s.model)&&<button className="secondary" disabled={busy} onClick={()=>configure(s.id)}>Настроить учет магазина</button>}
      </div>)}
      {shopNext && <button disabled={busy} onClick={()=>load(undefined,shopNext)}>Еще магазины</button>}
    </div>}
    {items && <details open><summary>Каталог кабинета · {items.length}</summary>
      {!items.length && <p>Каталог пуст.</p>}
      {items.map(i=><div className="detail-line" key={i.offer_id}><div><b>{i.name || i.offer_id}</b><small>Артикул: {i.offer_id}{i.market_sku ? " · SKU "+i.market_sku : ""}</small></div></div>)}
      {next && <button disabled={busy} onClick={()=>load(business,next)}>Еще товары</button>}
    </details>}
    </details>
    <YandexAccounting refresh={refresh}/>
  </section>;
}
