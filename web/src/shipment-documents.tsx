import { useEffect, useRef, useState } from "react";
import { FileText, Download, X, Paperclip, Pencil } from "lucide-react";
import { api, command, documentBlob, downloadDocument, Row, Attachment } from "./api";

const accept = "image/png,image/jpeg,image/webp,application/pdf";
const size = (bytes: number) => bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} КБ` : `${(bytes / 1024 / 1024).toFixed(1)} МБ`;

export function FilePicker({ files, onChange, disabled = false }: {
  files: Attachment[]; onChange: (files: Attachment[]) => void; disabled?: boolean;
}) {
  const [error, setError] = useState("");
  return <div className="attachment-picker">
    <label className="attachment-select">
      <span><Paperclip size={16} /> Добавить документы</span>
      <input type="file" multiple accept={accept} disabled={disabled} onChange={e => {
        const chosen = Array.from(e.target.files || []);
        const invalid = chosen.filter(f => f.size > 10 * 1024 * 1024 || !accept.split(",").includes(f.type));
        setError(invalid.length ? `Не добавлены: ${invalid.map(f => f.name).join(", ")}. Нужны фото или PDF до 10 МБ.` : "");
        const added = chosen.filter(f => !invalid.includes(f) && !files.some(x => x.file.name === f.name && x.file.size === f.size && x.file.lastModified === f.lastModified));
        onChange([...files, ...added.map(file => ({ file, title: file.name.replace(/\.[^.]+$/, "").slice(0, 200) }))]);
        e.target.value = "";
      }} />
    </label>
    <small className="muted">Фото или PDF, до 10 МБ каждый. Можно задать понятное название.</small>
    {error && <p className="error" role="alert">{error}</p>}
    {files.length > 0 && <ul className="document-list">{files.map((f, i) => <li key={`${f.file.name}-${i}`}>
      <FileText size={20} aria-hidden="true" />
      <label className="document-title-input">Название документа
        <input maxLength={200} value={f.title} disabled={disabled} placeholder="Например, Чек оплаты" onChange={e => onChange(files.map((x, n) => n === i ? {...x, title: e.target.value} : x))} />
        <small className="muted">{f.file.name} · {size(f.file.size)}</small>
      </label>
      <button type="button" className="icon-button" disabled={disabled} aria-label={`Убрать ${f.file.name}`} onClick={() => onChange(files.filter((_, n) => n !== i))}><X size={18} /></button>
    </li>)}</ul>}
  </div>;
}

function Preview({ doc, url, onClose }: { doc: Row; url: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.current?.showModal();
    return () => { document.body.style.overflow = previous; };
  }, []);
  return <dialog ref={dialog} className="document-preview" aria-label={doc.title || doc.filename} onCancel={e => { e.preventDefault(); onClose(); }}>
    <header>
      <span>{doc.title || doc.filename}</span>
      <button type="button" className="icon-button" aria-label="Скачать документ" onClick={() => downloadDocument(doc.id, doc.filename, "shipment-documents").catch(e => setError(e.message))}><Download size={20} /></button>
      <button type="button" className="icon-button" aria-label="Закрыть просмотр" onClick={onClose}><X size={24} /></button>
    </header>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="document-preview-body">
      {doc.content_type.startsWith("image/") ? <img src={url} alt={doc.title || doc.filename} /> : <>
        <iframe src={url} title={doc.title || doc.filename} />
        <p className="muted">Если PDF не отображается, скачайте его кнопкой сверху.</p>
      </>}
    </div>
  </dialog>;
}

function DocumentTile({ doc, onRename }: { doc: Row; onRename: (doc: Row) => void }) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(false);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(doc.title || doc.filename);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const tile = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl = "";
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(e => e.isIntersecting)) return;
      observer.disconnect();
      setError("");
      documentBlob(doc.id, controller.signal).then(blob => {
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob); setUrl(objectUrl);
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    }, { rootMargin: "200px" });
    if (tile.current) observer.observe(tile.current);
    return () => { observer.disconnect(); controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [doc.id, retry]);
  return <div className="document-tile" ref={tile}>
    <button type="button" className="document-thumb" aria-label={`Открыть ${doc.title || doc.filename}`} disabled={!url} onClick={() => setPreview(true)}>
      {url && doc.content_type.startsWith("image/") ? <img src={url} alt="" /> : <span><FileText size={28} /><small>{url ? "PDF" : error ? "Нет превью" : "Загрузка…"}</small></span>}
    </button>
    <div className="document-caption"><span title={doc.title || doc.filename}>{doc.title || doc.filename}<small>{size(doc.size)}</small></span>
      <button type="button" className="icon-button" aria-label={`Переименовать ${doc.title || doc.filename}`} onClick={() => { setTitle(doc.title || doc.filename); setEditing(true); }}><Pencil size={14} /></button>
    </div>
    {editing && <form className="document-rename" onSubmit={async e => {
      e.preventDefault(); if (busy) return; setBusy(true); setError("");
      try { const updated = await command("shipment.document.rename", {id: doc.id, title}); onRename(updated); setEditing(false); } catch(e) { setError((e as Error).message); } finally { setBusy(false); }
    }}>
      <input aria-label="Новое название документа" required maxLength={200} value={title} onChange={e => setTitle(e.target.value)} />
      <button className="secondary" disabled={busy || !title.trim()}>Сохранить</button>
      <button type="button" className="text-button" disabled={busy} onClick={() => setEditing(false)}>Отмена</button>
    </form>}
    {error && <div role="alert" className="document-error">{error}{!url && <button className="text-button" onClick={() => setRetry(n => n + 1)}>Повторить</button>}</div>}
    {preview && url && <Preview doc={doc} url={url} onClose={() => setPreview(false)} />}
  </div>;
}

export function ShipmentDocuments({ shipment, reload }: { shipment: Row; reload?: () => Promise<void> }) {
  const [files, setFiles] = useState<Attachment[]>([]);
  const [uploaded, setUploaded] = useState<Row[]>([]);
  const documents = [...new Map<number, Row>([...(shipment.documents || []), ...uploaded].map((d: Row) => [d.id, d])).values()];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function upload() {
    if (busy) return;
    setBusy(true); setError("");
    const failed: Attachment[] = [];
    const messages: string[] = [];
    for (const f of files) {
      const body = new FormData(); body.append("file", f.file); body.append("title", f.title);
      try {
        const doc = await api(`/shipments/${shipment.id}/document`, { method: "POST", body });
        setUploaded(current => [...current, doc]);
      } catch (e) { failed.push(f); messages.push(`${f.file.name}: ${(e as Error).message}`); }
    }
    setFiles(failed);
    try { await reload?.(); } catch { messages.push("Не удалось обновить данные поставки."); }
    setError(messages.join("; ")); setBusy(false);
  }
  return <section className="shipment-documents card" aria-label="Документы поставки">
    <h2>Документы <span className="muted">{documents.length}</span></h2>
    {documents.length === 0 && <p className="muted">Прикрепите чек оплаты или накладную — они останутся в этой поставке.</p>}
    <div className="document-grid">{documents.map(d => <DocumentTile key={d.id} doc={d} onRename={updated => setUploaded(current => [...current.filter(x => x.id !== updated.id), updated])} />)}</div>
    <FilePicker files={files} onChange={setFiles} disabled={busy} />
    {files.length > 0 && <button type="button" className="secondary" disabled={busy} onClick={upload}>{busy ? "Загружаю…" : `Загрузить (${files.length})`}</button>}
    {error && <p className="error" role="alert">{error}</p>}
  </section>;
}
