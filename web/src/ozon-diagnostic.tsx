import {useState} from "react";
import {api,Row} from "./api";
export function OzonDiagnostic(){
 const [number,setNumber]=useState("");const [kind,setKind]=useState("returns");const [query,setQuery]=useState("");
 const [returns,setReturns]=useState<Row[]>([]);const [next,setNext]=useState<number|null>(null);
 const [orders,setOrders]=useState<Row[]>([]);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 async function load(type=kind,posting=number,lastId=0){setBusy(true);setError("");try{
 const r=await api("/integrations/ozon/diagnostic",{method:"POST",body:JSON.stringify({kind:type,number:type==="returns"?"":posting.trim(),last_id:lastId})});
 if(type==="returns"){setReturns(old=>[...new Map([...(lastId?old:[]),...(r.data.returns??[])].map(x=>[String(x.id),x])).values()]);setNext(r.next_id??null);}
 else setOrders(old=>[r,...old.filter(x=>!(x.kind===r.kind&&x.number===r.number))]);
 }catch(e){setError(e instanceof Error?e.message:"Ошибка");}finally{setBusy(false);}}
 const [search,setSearch]=useState<Row>();
 async function findFbo(x:Row){
   const start=Date.parse(x.logistic?.return_date);
   if(!Number.isFinite(start)){setError("Ozon не передал дату возврата");return;}
   const end=Date.now();
   setSearch(undefined);setError("");setBusy(true);
   const found=new Map<string,Row>();
   try {
     for(let from=start;from<end;){
       const to=Math.min(end,from+364*86400000);let cursor="";const seen=new Set<string>();
       do {
         const page=await api("/integrations/ozon/fbo-search",{method:"POST",body:JSON.stringify({since:new Date(from).toISOString(),until:new Date(to).toISOString(),offer_id:x.product.offer_id,cursor})});
         for(const m of page.matches) found.set(m.number,m);
         cursor=page.cursor||"";if(cursor&&seen.has(cursor))throw new Error("Ozon повторил страницу FBO");seen.add(cursor);
       }while(cursor);
       from=to;
     }
     const returnedIds = new Set((x.exemplars ?? []).map((entry:Row) => String(entry.exemplar_id ?? "")).filter((id:string) => id && id !== "0"));
     const matches = [];
     for (const candidate of found.values()) {
       let verdict = "У возврата нет идентификатора экземпляра";
       if (returnedIds.size) {
         try {
           const posting = await api("/integrations/ozon/diagnostic", {method:"POST",body:JSON.stringify({kind:"fbo",number:candidate.number})});
           const ids: string[] = posting.exemplar_ids;
           verdict = ids.some(id => returnedIds.has(id)) ? "Подтвержден тот же экземпляр" : ids.length ? "Среди переданных экземпляров совпадения нет" : "Происхождение неизвестно: в ответе FBO нет идентификатора экземпляра";
         } catch (e) {
           verdict = e instanceof Error ? `Проверка не выполнена: ${e.message}` : "Проверка не выполнена";
         }
       }
       matches.push({...candidate, verdict});
     }
     setSearch({id:x.id,matches});
   }catch(e){setError(e instanceof Error?e.message:"Ошибка поиска FBO");}finally{setBusy(false);}
 }
 const details=(data:Row)=><details><summary>Технические данные</summary><pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:300,overflow:"auto"}}>{JSON.stringify(data,null,2)}</pre></details>;
 return <section className="delivery-extras"><h3>Проверка возвратов Ozon</h3><p className="muted">Загрузите возвраты, найдите Slim Pouch и нажмите «Проверить отправление». Учет не меняется. Поиск работает по загруженным страницам.</p>
 <label>Что загрузить<select disabled={busy} value={kind} onChange={e=>setKind(e.target.value)}><option value="returns">Возвраты</option><option value="fbs">FBS по номеру</option><option value="fbo">FBO по номеру</option></select></label>
 {kind!=="returns"&&<label>Полный номер отправления<input value={number} onChange={e=>setNumber(e.target.value)} placeholder="12345678-0001-1"/></label>}
 <button className="secondary" disabled={busy||(kind!=="returns"&&!number.trim())} onClick={()=>load()}>{busy?"Загружаю…":"Загрузить"}</button>
 {error&&<p className="error" role="alert">{error}</p>}
 {!!returns.length&&<><label>Найти товар или отправление<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Slim Pouch или артикул"/></label><small>Загружено возвратов: {returns.length}</small></>}
 {returns.filter(x=>[x.product?.name,x.product?.offer_id,x.product?.sku,x.posting_number].join(" ").toLowerCase().includes(query.toLowerCase())).map(x=>{
 const ids=(x.exemplars??[]).map((e:Row)=>String(e.exemplar_id??"")).filter((id:string)=>id&&id!=="0");
 const related=orders.filter(o=>o.exemplar_ids.some((id:string)=>ids.includes(id)));
 return <article className="line-block" key={x.id}><b>{x.product?.name||x.product?.offer_id||"Товар без названия"}</b>
 <small>Артикул: {x.product?.offer_id??"—"} · {x.product?.quantity??"—"} шт.</small><p>{x.schema} · Отправление {x.posting_number??"не передано"}</p><small>{x.return_reason_name}</small>
 <p>{ids.length?`Ozon передал идентификаторы экземпляров: ${ids.length}`:"Идентификатор экземпляра отсутствует — связь не подтверждена"}</p>
 {!!related.length&&<p className="notice">Совпадение экземпляра с загруженными отправлениями: {related.map(o=>o.number).join(", ")}. Совпадение с собственным заказом возврата не доказывает повторную продажу.</p>}
 {x.posting_number&&["fbs","fbo"].includes(String(x.schema).toLowerCase())&&<button className="secondary" disabled={busy} onClick={()=>load(String(x.schema).toLowerCase(),x.posting_number)}>Проверить отправление</button>}
 <button className="secondary" disabled={busy || !x.product?.offer_id} onClick={()=>findFbo(x)}>Найти FBO после возврата</button>
 {!x.product?.offer_id && <small>Для поиска нужен артикул товара из ответа Ozon.</small>}
 {search && search.id===x.id&&<div aria-live="polite"><p>Найдено FBO-отправлений этого артикула: {search.matches.length}.</p>{search.matches.map((m:Row)=><div className="line-block" key={m.number}><b>{m.number} · {m.status}</b><p>{m.verdict}</p></div>)}<small>Историческая проверка. Суммы в продажи и прибыль не добавляются.</small></div>}
 {details(x)}</article>})}
 {next!=null&&<button disabled={busy} className="secondary" onClick={()=>load("returns","",next)}>Загрузить еще 100 возвратов</button>}
 {orders.map(r=><article className="line-block" key={r.kind+r.number}><b>{r.kind.toUpperCase()} {r.number}</b><p>Статус Ozon: {r.data.result?.status??"не передан"}</p><p>{r.exemplar_ids.length?`Идентификаторов экземпляров: ${r.exemplar_ids.length}`:"Ozon не передал идентификаторы экземпляров"}</p>{details(r.data)}</article>)}
 {(returns.length>0||orders.length>0)&&<button className="text-button" onClick={()=>{setReturns([]);setOrders([]);setNext(null);}}>Очистить просмотр</button>}
 </section>;
}
