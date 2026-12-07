import {useEffect,useState} from "react";
import {PackageCheck,ChevronDown,ChevronRight} from "lucide-react";
import {api,command,iso,today,Row} from "./api";

function counted(n:number,words:string[]) {const k=new Intl.PluralRules("ru").select(n);return `${n} ${words[k==="one"?0:k==="few"?1:2]}`;}

function ReturnRow({row,admin,refresh}:{row:Row;admin:boolean;refresh:()=>Promise<void>}) {
  const [expanded,setExpanded]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const [when,setWhen]=useState(today()),[destination,setDestination]=useState("fbs"),[received,setReceived]=useState(false);
  return <article className="return-inbox-row">
    <div className="return-inbox-meta"><span>{row.source==="ozon"?"Ozon":"Яндекс · "+row.shop}</span>
      <span className={row.ready?"return-ready":"muted"}>{row.label==="PICKED"?"Получен — проверьте":row.ready?"Можно забирать":"Ожидает сверки"}</span></div>
    <b>{row.product} · {row.quantity} шт.</b><small>Заказ {row.number}</small>
    <p className="muted">{row.source==="ozon"?row.label||row.message:({READY_FOR_PICKUP:"Прибыл в пункт выдачи",PICKED:"Выдан продавцу",IN_TRANSIT:"Возврат в пути"} as Row)[row.label]||row.message}</p>
    {admin?<button className="secondary full" aria-expanded={expanded} onClick={()=>{setExpanded(!expanded);setError("");}}> {expanded?"Свернуть":row.collected?"Принять на склад":"Подтвердить получение"}<ChevronDown size={16}/></button>:
      <small className="muted">Приём подтверждает администратор</small>}
    {expanded&&<form className="form return-inbox-form" onSubmit={async e=>{
      e.preventDefault();setBusy(true);setError("");
      try {await command("marketplace.return.receive",{client:row.client,ref:row.ref,received,destination,date:iso(when)});await refresh();}
      catch(e){setError((e as Error).message);}
      finally{setBusy(false);}
    }}>
      <label>Дата фактического получения<input type="datetime-local" value={when} onChange={e=>setWhen(e.target.value)} required disabled={busy}/></label>
      <label>Результат проверки<select value={destination} onChange={e=>setDestination(e.target.value)} disabled={busy}>
        <option value="fbs">Годен — на свой склад</option><option value="defect">Брак — отдельно от продажи</option>
      </select></label>
      <label className="return-received"><input type="checkbox" checked={received} onChange={e=>setReceived(e.target.checked)} disabled={busy}/>Товар уже забрал и проверил</label>
      <small className="muted">Старая или новая партия определяется по исходному заказу. Остаток обновится после подтверждения.</small>
      {error&&<p className="error" role="alert">{error}</p>}
      <button className="primary full" disabled={busy||!received}>{busy?"Сохраняю…":"Подтвердить приём"}</button>
    </form>}
  </article>;
}

export function ReturnInbox({initial=[],admin,reload}:{initial?:Row[];admin:boolean;reload?:()=>Promise<void>}) {
  const [items,setItems]=useState(initial),[error,setError]=useState("");
  const [expanded,setExpanded]=useState<string>();
  useEffect(()=>{let active=true;
    const refresh=()=>api("/returns").then(r=>{if(active){setItems(r.items);setError("");}}).catch(e=>{if(active)setError(e.message);});
    refresh();const timer=setInterval(refresh,30000);return()=>{active=false;clearInterval(timer);};
  },[]);
  async function refresh(){const r=await api("/returns");setItems(r.items);await reload?.();}
  const groups=[{id:"pickup",title:"К получению",rows:items.filter(r=>r.ready)},
    {id:"collected",title:"Принять на склад",rows:items.filter(r=>r.collected)}].filter(g=>g.rows.length);
  if(!groups.length)return null;
  return <>{groups.map(group=><section className="return-pickups" key={group.id}>
    <button className="dispatch-banner" aria-expanded={expanded===group.id} onClick={()=>setExpanded(expanded===group.id?undefined:group.id)}>
      <span className="icon-tile"><PackageCheck/></span><span><b>{group.title}</b><small>{group.id==="collected"?"Уже получены · ":""}{counted(group.rows.length,["возврат","возврата","возвратов"])} · {counted(group.rows.reduce((n,r)=>n+r.quantity,0),["товар","товара","товаров"])}</small></span><ChevronRight/>
    </button>
    {expanded===group.id&&<div className="card return-inbox">
      {error&&<p className="error" role="alert">Не удалось обновить возвраты: {error}</p>}
      {group.rows.map(r=><ReturnRow key={r.client+"/"+r.ref} row={r} admin={admin} refresh={refresh}/>)}
    </div>}
  </section>)}</>;
}
