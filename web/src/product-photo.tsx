import {useEffect, useRef, useState} from "react";
import {Camera, Package, Trash2} from "lucide-react";
import {api, readProductPhoto, Row} from "./api";

export function ProductImage({product}: {product:Row}) {
  const [photo, setPhoto] = useState<{key:string;url:string}>();
  useEffect(() => {
    if (!product.photo_key) return;
    const controller = new AbortController();
    let url = "";
    readProductPhoto(product.id, product.photo_key, controller.signal).then(blob => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setPhoto({key:product.photo_key,url});
    }).catch(() => { if (!controller.signal.aborted) setPhoto(undefined); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [product.id, product.photo_key]);
  return photo && photo.key === product.photo_key ?
    <img src={photo.url} alt={product.name} className="product-photo"/> : <Package size={30} strokeWidth={1.3} aria-hidden="true"/>;
}

async function preparePhoto(file:File): Promise<Blob> {
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const scale = Math.min(1, 1200 / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Не удалось обработать фото");
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve,reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error("Не удалось обработать фото")), "image/webp", 0.88));
  } finally { URL.revokeObjectURL(url); }
}

export function ProductPhotoEditor({product,reload}: {product:Row;reload?:()=>Promise<void>}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  async function change(file?:File) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      if (file) {
        const blob = await preparePhoto(file);
        const body = new FormData(); body.append("file",blob,"product.webp");
        await api(`/products/${product.id}/photo`,{method:"POST",body});
      } else {
        await api(`/products/${product.id}/photo`,{method:"DELETE"});
      }
      await reload?.();
    } catch (e) { setError(file ? "Не удалось сохранить фото. " + (e as Error).message : (e as Error).message); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  return <section className="product-photo-editor" aria-label="Фото товара">
    <div className="product-photo-preview"><ProductImage product={product}/></div>
    <div>
      <button type="button" className="secondary" disabled={busy} onClick={()=>input.current?.click()}><Camera size={17}/>{busy ? "Сохранение…" : product.photo_key ? "Заменить фото" : "Добавить фото"}</button>
      <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" aria-label="Выбрать фото товара" hidden onChange={e=>{const file=e.target.files?.[0];if(file)void change(file);}}/>
      {product.photo_key && <button type="button" className="text-button negative" disabled={busy} onClick={()=>void change()}><Trash2 size={15}/> Удалить фото</button>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  </section>;
}
