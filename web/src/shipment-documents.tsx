import { useState } from "react";
import { FileText, Image as ImageIcon, Download, X, Paperclip } from "lucide-react";
import { api, downloadDocument, Row } from "./api";

const accept = "image/png,image/jpeg,image/webp,application/pdf";
const size = (bytes: number) => bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} КБ` : `${(bytes / 1024 / 1024).toFixed(1)} МБ`;

export function FilePicker({ files, onChange, disabled = false }: {
  files: File[]; onChange: (files: File[]) => void; disabled?: boolean;
}) {
  const [error, setError] = useState("");
  return <div className="attachment-picker">
    <label className="attachment-select">
      <span><Paperclip size={16} /> Добавить документы</span>
      <input type="file" multiple accept={accept} disabled={disabled} onChange={e => {
        const chosen = Array.from(e.target.files || []);
        const invalid = chosen.filter(f => f.size > 10 * 1024 * 1024 || !accept.split(",").includes(f.type));
        setError(invalid.length ? `Не добавлены: ${invalid.map(f => f.name).join(", ")}. Нужны фото или PDF до 10 МБ.` : "");
        onChange([...files, ...chosen.filter(f => !invalid.includes(f) && !files.some(x => x.name === f.name && x.size === f.size && x.lastModified === f.lastModified))]);
        e.target.value = "";
      }} />
    </label>
    <small className="muted">Чек оплаты, накладная и другие документы. Фото или PDF, до 10 МБ каждый.</small>
    {error && <p className="error" role="alert">{error}</p>}
    {files.length > 0 && <ul className="document-list">{files.map((f, i) => <li key={`${f.name}-${i}`}>
      <FileText size={20} aria-hidden="true" /><span className="document-name" title={f.name}>{f.name}<small>{size(f.size)}</small></span>
      <button type="button" className="icon-button" disabled={disabled} aria-label={`Убрать ${f.name}`} onClick={() => onChange(files.filter((_, n) => n !== i))}><X size={18} /></button>
    </li>)}</ul>}
  </div>;
}

export function ShipmentDocuments({ shipment, reload }: { shipment: Row; reload?: () => Promise<void> }) {
  const [files, setFiles] = useState<File[]>([]);
  const [uploaded, setUploaded] = useState<Row[]>([]);
  const documents = [...new Map<number, Row>([...(shipment.documents || []), ...uploaded].map((d: Row) => [d.id, d])).values()];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [opening, setOpening] = useState<number>();
  async function upload() {
    if (busy) return;
    setBusy(true); setError("");
    const failed: File[] = [];
    const messages: string[] = [];
    for (const f of files) {
      const body = new FormData(); body.append("file", f);
      try {
        const doc = await api(`/shipments/${shipment.id}/document`, { method: "POST", body });
        setUploaded(current => [...current, doc]);
      } catch (e) { failed.push(f); messages.push(`${f.name}: ${(e as Error).message}`); }
    }
    setFiles(failed);
    try { await reload?.(); } catch { messages.push("Документы загружены, но обновить остальные данные не удалось."); }
    setError(messages.join("; ")); setBusy(false);
  }
  return <section className="shipment-documents card" aria-label="Документы поставки">
    <h2>Документы <span className="muted">{documents.length}</span></h2>
    {documents.length === 0 && <p className="muted">Прикрепите чек оплаты или накладную — они останутся в этой поставке.</p>}
    <ul className="document-list">{documents.map(d => <li key={d.id}>
      {d.content_type.startsWith("image/") ? <ImageIcon size={22} aria-hidden="true" /> : <FileText size={22} aria-hidden="true" />}
      <span className="document-name" title={d.filename}>{d.filename}<small>{d.content_type === "application/pdf" ? "PDF" : "Фото"} · {size(d.size)}</small></span>
      <button type="button" className="icon-button" aria-label={`Скачать ${d.filename}`} disabled={opening !== undefined} onClick={async () => {
        setOpening(d.id); setError("");
        try { await downloadDocument(d.id, d.filename, "shipment-documents"); } catch(e) { setError((e as Error).message); } finally { setOpening(undefined); }
      }}><Download size={18} /></button>
    </li>)}</ul>
    <FilePicker files={files} onChange={setFiles} disabled={busy} />
    {files.length > 0 && <button type="button" className="secondary" disabled={busy} onClick={upload}>{busy ? "Загружаю…" : `Загрузить (${files.length})`}</button>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
