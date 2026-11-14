import {useState} from "react";
import {command,Row} from "./api";

export function OpeningDraft({product, saved}: {product:Row, saved?:Row}) {
  const [fbs,setFbs] = useState(String(saved?.fbs ?? ""));
  const [status,setStatus] = useState("");
  const [busy,setBusy] = useState(false);
  return <details><summary>{product.name}</summary><form onSubmit={async e=>{
    e.preventDefault(); setBusy(true); setStatus("");
    try {await command("ozon.opening.save",{product_id:product.id, as_of:new Date().toISOString(), fbs, fbo:0}); setStatus("Старый остаток сохранен");}
    catch(e){setStatus((e as Error).message);} finally {setBusy(false);}
  }} onChange={()=>setStatus("")}>
    <label>Старые сумки у вас, шт.<input required type="number" min="0" value={fbs} onChange={e=>setFbs(e.target.value)}/></label>
    <button className="secondary" disabled={busy}>Сохранить старый остаток</button><small role="status">{status}</small>
  </form></details>;
}
