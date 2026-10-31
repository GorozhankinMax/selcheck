import {OzonDiagnostic} from "./ozon-diagnostic";
import {useState} from "react";
import {api, Row} from "./api";
export function OzonConnection() {
  const [result,setResult]=useState<Row>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  async function check() {
    setBusy(true);setError("");setResult(undefined);
    try {setResult(await api("/integrations/ozon/preview"));}
    catch(e) {setError(e instanceof Error ? e.message : "Ошибка подключения");}
    finally {setBusy(false);}
  }
  return <section>
    <h3>Ozon — проверка доступа</h3>
    <p className="muted">Просмотр каталога. Заказы, остатки и деньги в SelCheck не изменяются.</p>
    <button className="secondary full" disabled={busy} onClick={check}>{busy ? "Проверяю…" : "Проверить подключение Ozon"}</button>
    {error && <p className="error" role="alert">{error}</p>}
    {result && <div aria-live="polite"><p>Доступ подтвержден. Получено товаров: {result.items.length}{result.total != null ? ` из ${result.total}` : ""}.</p>
      {result.limited && <p className="muted">Предпросмотр ограничен первыми 100 товарами.</p>}
      <details><summary>Артикулы Ozon</summary>{result.items.map((i: Row)=><div className="detail-line" key={i.product_id}><span>{i.offer_id}</span><small>ID {i.product_id}</small></div>)}</details>
    </div>}
    <OzonDiagnostic/>
  </section>;
}
