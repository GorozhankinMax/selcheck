import {useState} from "react";
import {api, Row} from "./api";

export function YandexLinks({selected,onChange,disabled}: {selected:Row[];onChange:(links:Row[])=>void;disabled:boolean}) {
  const [shops,setShops]=useState<Row[]>([]), [items,setItems]=useState<Row[]>([]);
  const [business,setBusiness]=useState(0), [next,setNext]=useState("");
  const [busy,setBusy]=useState(false), [error,setError]=useState("");
  async function load(id=0,cursor="") {
    setBusy(true);setError("");
    try {
      const r=await api(`/integrations/yandex/preview?business_id=${id || ""}&page_token=${encodeURIComponent(cursor)}`.replace("business_id=&",""));
      if(id){setBusiness(id);setItems(old=>cursor?[...old,...r.items]:r.items);setNext(r.next||"");}
      else setShops(r.shops);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="delivery-extras"><h3>Связи с Яндекс Маркетом</h3>
    <p className="muted">Выберите артикул той же модели, продаваемой по одной штуке. Остатки при связывании не переносятся.</p>
    {selected.map(l=><div className="detail-line" key={l.business_id+"/"+l.offer_id}><span>{l.offer_id} · кабинет {l.business_id}</span>
      <button type="button" className="secondary" disabled={disabled||busy} onClick={()=>onChange(selected.filter(x=>x.business_id!==l.business_id||x.offer_id!==l.offer_id))}>Убрать</button></div>)}
    <button type="button" className="secondary full" disabled={disabled||busy} onClick={()=>load()}>Выбрать артикул Яндекса</button>
    {shops.map(s=><button type="button" className="secondary" key={s.id} disabled={disabled||busy} onClick={()=>load(s.business_id)}>{s.name} · {s.model}</button>)}
    {items.map(i=><label className="check" key={i.offer_id}><input type="checkbox" disabled={disabled||busy}
      checked={selected.some(x=>x.business_id===business&&x.offer_id===i.offer_id)}
      onChange={e=>onChange(e.target.checked?[...selected,{business_id:business,offer_id:i.offer_id}]:selected.filter(x=>x.business_id!==business||x.offer_id!==i.offer_id))}/>
      <span>{i.name||i.offer_id}<small>{i.offer_id}</small></span></label>)}
    {next&&<button type="button" disabled={busy||disabled} onClick={()=>load(business,next)}>Еще товары</button>}
    {error&&<p className="error" role="alert">{error}</p>}
    <small>Связи сохранятся вместе с карточкой товара.</small>
  </section>;
}
