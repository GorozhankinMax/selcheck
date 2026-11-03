import {PostingFinance} from "./ozon-finance";
import {useEffect, useRef, useState} from "react";
import {api,Row} from "./api";
type SearchJob = {id:number; from:number; end:number; cursor:string; seen:string[]; pages:number; checked:number; matches:Row[]; phase:string; message?:string};
export function OzonDiagnostic(){
 const [number,setNumber]=useState("");const [kind,setKind]=useState("returns");const [query,setQuery]=useState("");
 const [returns,setReturns]=useState<Row[]>([]);const [next,setNext]=useState<number|null>(null);
 const [orders,setOrders]=useState<Row[]>([]);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 async function load(type=kind,posting=number,lastId=0){setBusy(true);setError("");try{
 const r=await api("/integrations/ozon/diagnostic",{method:"POST",body:JSON.stringify({kind:type,number:type==="returns"?"":posting.trim(),last_id:lastId})});
 if(type==="returns"){setReturns(old=>[...new Map([...(lastId?old:[]),...(r.data.returns??[])].map(x=>[String(x.id),x])).values()]);setNext(r.next_id??null);}
 else setOrders(old=>[r,...old.filter(x=>!(x.kind===r.kind&&x.number===r.number))]);
 }catch(e){setError(e instanceof Error?e.message:"Ошибка");}finally{setBusy(false);}}
 const [search,setSearch]=useState<SearchJob>();
 const active = useRef<AbortController | null>(null);
 useEffect(() => () => active.current?.abort(), []);
 async function findFbo(x:Row, resume=false){
   if(active.current) return;
   const start = Date.parse(x.logistic?.return_date);
   const end = Date.now();
   const job:SearchJob = resume && search && search.id === x.id ? {...search, matches:[...search.matches]} : {
     id:x.id, from:start, end, cursor:"", seen:[] as string[], pages:0, checked:0, matches:[] as Row[], phase:"scan"
   };
   const controller = new AbortController();
   active.current = controller;
   setBusy(true);setError("");
   const show = (message:string) => setSearch({...job,matches:[...job.matches],message});
   async function request(path:string, body:Row){
     const timer = window.setTimeout(()=>controller.abort("timeout"),30000);
     try { return await api(path,{method:"POST",signal:controller.signal,body:JSON.stringify(body)}); }
     finally {window.clearTimeout(timer);}
   }
   try {
     if(!Number.isFinite(job.from) || job.from>job.end){job.phase="invalid";show("Проверьте дату возврата: Ozon передал некорректную дату");return;}
     const returnedIds=new Set((x.exemplars ?? []).map((e:Row)=>String(e.exemplar_id??"")).filter((id:string)=>id&&id!=="0"));
     while(job.from<job.end){
       const to=Math.min(job.end,job.from+364*86400000);
       show(`Ищу отправления. Страница ${job.pages+1}. Найдено: ${job.matches.length}.`);
       const page=await request("/integrations/ozon/fbo-search",{since:new Date(job.from).toISOString(),until:new Date(to).toISOString(),offer_id:x.product.offer_id,cursor:job.cursor});
       const next=page.cursor || "";
       if(next && job.seen.includes(next)) throw new Error("Ozon повторил страницу FBO");
       const found=new Map<string,Row>(job.matches.map((m:Row)=>[m.number,m]));
       for(const m of page.matches.filter((m:Row)=>m.number!==x.posting_number))found.set(m.number,{...m,verdict:"Ожидает сверки"});
       job.matches=[...found.values()];job.pages++;job.cursor=next;
       if(next)job.seen=[...job.seen,next];else{job.from=to;job.seen=[];}
     }
     job.phase="verify";
     while(job.checked<job.matches.length){
       const i=job.checked, candidate=job.matches[i];
       show(`Сверяю экземпляр ${i+1} из ${job.matches.length}.`);
       let matchedIds:string[]=[];
       let missingIds=true;
       let verdict="У возврата нет идентификатора экземпляра";
       if(returnedIds.size){
         const posting=await request("/integrations/ozon/diagnostic",{kind:"fbo",number:candidate.number});
         const ids:string[]=posting.exemplar_ids;
         matchedIds=ids.filter(id=>returnedIds.has(id));
         missingIds=!ids.length || !returnedIds.size;
         verdict=matchedIds.length?"Подтвержден тот же экземпляр":ids.length?"Совпадения экземпляра нет":"Происхождение неизвестно: в ответе FBO нет идентификатора экземпляра";
       }
       job.matches[i]={...candidate,verdict,matchedIds,missingIds};job.checked++;
     }
     job.phase="done";show(`Поиск завершен. Проверено страниц: ${job.pages}.`);
   } catch(e){
     show(controller.signal.aborted ? (controller.signal.reason==="timeout" ? "Ozon не ответил за 30 секунд. Можно продолжить." : "Поиск остановлен.") : (e instanceof Error?e.message:"Ошибка поиска FBO"));
   } finally {active.current=null;setBusy(false);}
 }
 const confirmed = search?.matches.filter(m=>m.matchedIds?.length) ?? [];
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
 <button className="secondary" disabled={busy || !x.product?.offer_id} onClick={()=>findFbo(x)}>Найти эту сумку в FBO</button>
 {!x.product?.offer_id && <small>Для поиска нужен артикул товара из ответа Ozon.</small>}
 {search && search.id===x.id&&<div aria-live="polite"><p>{search.message}</p>{active.current ? <button className="secondary" onClick={()=>active.current?.abort()}>Остановить поиск</button> : !["invalid","done"].includes(search.phase) && <button className="secondary" disabled={busy} onClick={()=>findFbo(x,true)}>Продолжить поиск</button>}<p>Проверено отправлений модели: {search.checked} из {search.matches.length}. Без идентификатора для сравнения: {search.matches.filter(m=>m.missingIds).length}.</p><b>Подтвержденные отправления этой сумки: {confirmed.length}</b>{search.phase==="done" && !confirmed.length && <p>По данным Ozon повторную отправку именно этой сумки подтвердить не удалось.</p>}{confirmed.map((m:Row)=><div className="line-block" key={m.number}><b>{m.number} · {m.status}</b><p>Совпал ID экземпляра: {m.matchedIds.join(", ")}</p></div>)}<small>Историческая проверка. Суммы в продажи и прибыль не добавляются.</small></div>}
 {x.posting_number && <PostingFinance posting={x.posting_number}/>} {details(x)}</article>})}
 {next!=null&&<button disabled={busy} className="secondary" onClick={()=>load("returns","",next)}>Загрузить еще 100 возвратов</button>}
 {orders.map(r=><article className="line-block" key={r.kind+r.number}><b>{r.kind.toUpperCase()} {r.number}</b><p>Статус Ozon: {r.data.result?.status??"не передан"}</p><p>{r.exemplar_ids.length?`Идентификаторов экземпляров: ${r.exemplar_ids.length}`:"Ozon не передал идентификаторы экземпляров"}</p><PostingFinance posting={r.number}/>{details(r.data)}</article>)}
 {(returns.length>0||orders.length>0)&&<button className="text-button" onClick={()=>{setReturns([]);setOrders([]);setNext(null);}}>Очистить просмотр</button>}
 </section>;
}
