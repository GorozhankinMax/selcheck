import {useState} from "react";
import {api,Row} from "./api";
export function OzonDiagnostic(){
 const [number,setNumber]=useState("");const [kind,setKind]=useState("fbs");
 const [results,setResults]=useState<Row[]>([]);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 async function load(lastId=0){setBusy(true);setError("");try{const r=await api("/integrations/ozon/diagnostic",{method:"POST",body:JSON.stringify({kind,number:kind==="returns"?"":number.trim(),last_id:lastId})});setResults(old=>[r,...old].slice(0,20));}catch(e){setError(e instanceof Error?e.message:"Ошибка");}finally{setBusy(false);}}
 const matches=[...new Set(results.flatMap(r=>r.exemplar_ids))].filter(id=>results.filter(r=>r.exemplar_ids.includes(id)).length>1);
 return <section className="delivery-extras"><h3>Диагностика заказов и возвратов</h3><p className="muted">Только просмотр. Данные не записываются в учет. Загрузите исходное FBS-отправление, возвраты и известное повторное FBO-отправление.</p>
 <label>Что загрузить<select disabled={busy} value={kind} onChange={e=>setKind(e.target.value)}><option value="fbs">FBS-отправление</option><option value="returns">Возвраты — по 100 записей</option><option value="fbo">FBO-отправление</option></select></label>
 {kind!=="returns"&&<label>Номер отправления (с последним суффиксом)<input value={number} onChange={e=>setNumber(e.target.value)} placeholder="12345678-0001-1"/></label>}
 <button className="secondary" disabled={busy||(kind!=="returns"&&!number.trim())} onClick={()=>load()}>{busy?"Загружаю…":"Загрузить для проверки"}</button>
 {error&&<p className="error" role="alert">{error}</p>}
 {!!matches.length&&<p className="notice">Повторяющиеся exemplar_id: {matches.join(", ")}. Сверьте номера отправлений: повторная загрузка того же ответа тоже дает совпадение. Это еще не доказательство полной цепочки.</p>}
 {results.map((r,index)=><div className="line-block" key={index}><b>{r.kind.toUpperCase()} {r.number}</b><p>Идентификаторы экземпляров: {r.exemplar_ids.length?r.exemplar_ids.join(", "):"Ozon не передал"}</p>
 <details><summary>Данные для сверки</summary><pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:400,overflow:"auto"}}>{JSON.stringify(r.data,null,2)}</pre></details>
 {r.next_id!=null&&kind==="returns"&&<button disabled={busy} className="secondary" onClick={()=>load(r.next_id)}>Следующие 100 возвратов</button>}</div>)}
 {!!results.length&&<button className="text-button" onClick={()=>setResults([])}>Очистить результаты просмотра</button>}
 </section>;
}
