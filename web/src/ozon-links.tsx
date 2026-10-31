import {useState} from "react";
import {api, Row} from "./api";
export function OzonLinks({selected,onChange,products,currentId,initial,disabled}: {selected:number[];onChange:(ids:number[])=>void;products:Row[];currentId?:number;initial:Row[];disabled:boolean}) {
 const [catalog,setCatalog]=useState<Row[]>(initial.map(x=>({product_id:x.external_id,offer_id:x.offer_id})));
 const [query,setQuery]=useState("");const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 async function load(){setBusy(true);setError("");try{const r=await api("/integrations/ozon/preview");setCatalog(old=>[...r.items,...old.filter(x=>!r.items.some((y:Row)=>y.product_id===x.product_id))]);}catch(e){setError(e instanceof Error?e.message:"Ошибка загрузки");}finally{setBusy(false);}}
 return <section className="delivery-extras"><h3>Связи с Ozon</h3><p className="muted">Выбирайте ту же физическую модель, одну штуку. Комплекты пока не поддерживаются. Связь не переносит остатки.</p>
 <button type="button" className="secondary" disabled={disabled||busy} onClick={load}>{busy?"Загружаю…":"Выбрать товары Ozon"}</button>
 {error&&<p className="error" role="alert">{error}</p>}
 {!!catalog.length&&<><label>Поиск по артикулу или ID<input value={query} onChange={e=>setQuery(e.target.value)}/></label><small>Показаны товары из первых 100 позиций каталога. Названия пока доступны как артикулы продавца.</small>
 {catalog.filter(x=>(x.offer_id+" "+x.product_id).toLowerCase().includes(query.toLowerCase())).map(x=>{const owner=products.find(p=>p.id!==currentId&&p.ozon_links?.some((l:Row)=>l.external_id===x.product_id));return <label className="check" key={x.product_id}><input type="checkbox" disabled={disabled||!!owner} checked={selected.includes(x.product_id)} onChange={e=>onChange(e.target.checked?[...selected,x.product_id]:selected.filter(id=>id!==x.product_id))}/><span>{x.offer_id}<small>ID {x.product_id}{owner?` · Связан: ${owner.name}`:""}</small></span></label>})}</>}
 <small>Связи применятся вместе с сохранением карточки товара.</small></section>;
}
