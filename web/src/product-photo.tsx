import {useEffect, useRef, useState} from "react";
import {Camera, Package, Trash2} from "lucide-react";
import {api, readProductPhoto, Row} from "./api";

export function ProductImage({product}: {product:Row}) {
  const [photo, setPhoto] = useState<{key:string;url:string;background:string}>();
  useEffect(() => {
    if (!product.photo_key) return;
    const controller = new AbortController();
    let url = "";
    readProductPhoto(product.id, product.photo_key, controller.signal).then(async blob => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(blob);
      const source = new Image(); source.src=url; await source.decode();
      if (controller.signal.aborted) return;
      // Continue the photo's own background when text makes the card taller.
      // Keep the entire saved square visible instead of cropping it again.
      const canvas=document.createElement("canvas");canvas.width=1;canvas.height=1;
      const context=canvas.getContext("2d");let background="#f2f2f2";
      if(context){context.drawImage(source,0,0,1,1,0,0,1,1);const [r,g,b,a]=context.getImageData(0,0,1,1).data;background=`rgba(${r},${g},${b},${a/255})`;}
      setPhoto({key:product.photo_key,url,background});
    }).catch(() => { if (!controller.signal.aborted) setPhoto(undefined); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [product.id, product.photo_key]);
  return photo && photo.key === product.photo_key ?
    <img src={photo.url} alt={product.name} className="product-photo" style={{backgroundColor:photo.background}}/> : <Package size={30} strokeWidth={1.3} aria-hidden="true"/>;
}

function PhotoCrop({file,busy,onSave,onClose}: {file:File;busy:boolean;onSave:(blob:Blob)=>Promise<void>;onClose:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const drag = useRef<{id:number;x:number;y:number;left:number;top:number} | undefined>(undefined);
  const [source,setSource] = useState<{image:HTMLImageElement;url:string}>();
  const [zoom,setZoom] = useState(1);
  const [position,setPosition] = useState({x:0,y:0});
  const [error,setError] = useState("");
  const [processing,setProcessing] = useState(false);
  const locked = busy || processing;
  useEffect(() => {
    dialog.current?.showModal();
    const url = URL.createObjectURL(file);
    const image = new Image(); let active = true;
    image.src = url;
    image.decode().then(()=>{if(active)setSource({image,url});}).catch(()=>{if(active)setError("Не удалось открыть фото. Выберите JPEG, PNG или WebP.");});
    return ()=>{active=false;URL.revokeObjectURL(url);};
  }, [file]);
  const scale = source ? Math.max(300/source.image.naturalWidth,300/source.image.naturalHeight)*zoom : 1;
  const width = (source?.image.naturalWidth || 300)*scale;
  const height = (source?.image.naturalHeight || 300)*scale;
  const clamp = (x:number,y:number) => ({x:Math.max(-(width-300)/2,Math.min((width-300)/2,x)),y:Math.max(-(height-300)/2,Math.min((height-300)/2,y))});
  const offset = clamp(position.x,position.y);
  async function save() {
    if (!source || locked) return;
    setProcessing(true);setError("");
    try {
      const side = Math.max(1, Math.min(900, Math.round(300/scale)));
      const canvas = document.createElement("canvas");canvas.width=side;canvas.height=side;
      const context=canvas.getContext("2d");if(!context)throw new Error("Не удалось обработать фото");
      context.imageSmoothingQuality="high";
      context.drawImage(source.image,((width-300)/2-offset.x)/scale,((height-300)/2-offset.y)/scale,300/scale,300/scale,0,0,side,side);
      const blob = await new Promise<Blob>((resolve,reject)=>canvas.toBlob(value=>value?resolve(value):reject(new Error("Не удалось обработать фото")),"image/webp",0.82));
      await onSave(blob);
    } catch(e) {setError((e as Error).message);}
    finally {setProcessing(false);}
  }
  return <dialog ref={dialog} className="photo-crop-dialog" aria-labelledby="photo-crop-title" onCancel={e=>{e.preventDefault();if(!locked)onClose();}}>
    <h2 id="photo-crop-title">Кадрировать фото</h2>
    <p id="photo-crop-help">Перемещайте фото и меняйте масштаб. В карточке будет виден этот фрагмент.</p>
    <div className="photo-crop-frame" role="group" aria-label="Квадратная рамка фото" aria-describedby="photo-crop-help" tabIndex={0}
      onKeyDown={e=>{if(locked)return;const moves:Record<string,[number,number]>={ArrowLeft:[-10,0],ArrowRight:[10,0],ArrowUp:[0,-10],ArrowDown:[0,10]};if(moves[e.key]){e.preventDefault();const [x,y]=moves[e.key];setPosition(clamp(offset.x+x,offset.y+y));}}}
      onPointerDown={e=>{if(locked||!source)return;e.currentTarget.setPointerCapture(e.pointerId);drag.current={id:e.pointerId,x:e.clientX,y:e.clientY,left:offset.x,top:offset.y};}}
      onPointerMove={e=>{const start=drag.current;if(!start||start.id!==e.pointerId||locked)return;const factor=300/e.currentTarget.getBoundingClientRect().width;setPosition(clamp(start.left+(e.clientX-start.x)*factor,start.top+(e.clientY-start.y)*factor));}}
      onPointerUp={()=>{drag.current=undefined;}} onPointerCancel={()=>{drag.current=undefined;}} onLostPointerCapture={()=>{drag.current=undefined;}}>
      {source ? <img src={source.url} alt="Фото для кадрирования" draggable={false} style={{width:`${width/3}%`,height:`${height/3}%`,transform:`translate(-50%, -50%) translate(${offset.x/width*100}%, ${offset.y/height*100}%)`}}/> : <span>Загрузка фото…</span>}
      <span className="photo-crop-grid" aria-hidden="true"/>
    </div>
    <label className="photo-crop-zoom">Масштаб<input type="range" min="1" max="4" step="0.01" value={zoom} disabled={locked||!source} onChange={e=>{setPosition(offset);setZoom(Number(e.target.value));}}/></label>
    {error && <p className="error" role="alert">{error}</p>}
    <div className="photo-crop-actions"><button type="button" className="secondary" disabled={locked} onClick={onClose}>Отмена</button><button type="button" className="primary" disabled={locked||!source} onClick={()=>void save()}>{locked?"Сохранение…":"Сохранить фото"}</button></div>
  </dialog>;
}

export function ProductPhotoEditor({product,reload}: {product:Row;reload?:()=>Promise<void>}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [selected,setSelected] = useState<File>();
  async function change(file?:Blob) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      if (file) {
        const body = new FormData(); body.append("file",file,"product.webp");
        await api(`/products/${product.id}/photo`,{method:"POST",body});
      } else {
        await api(`/products/${product.id}/photo`,{method:"DELETE"});
      }
      await reload?.();
      setSelected(undefined);
    } catch (e) { if(file)throw e;setError((e as Error).message); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  return <section className="product-photo-editor" aria-label="Фото товара">
    <div className="product-photo-preview"><ProductImage product={product}/></div>
    <div>
      <button type="button" className="secondary" disabled={busy} onClick={()=>input.current?.click()}><Camera size={17}/>{busy ? "Сохранение…" : product.photo_key ? "Заменить фото" : "Добавить фото"}</button>
      <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" aria-label="Выбрать фото товара" hidden onChange={e=>{const file=e.target.files?.[0];e.target.value="";if(file){setError("");if(file.size>10*1024*1024)setError("Выберите фото размером до 10 МБ.");else setSelected(file);}}}/>
      {product.photo_key && <button type="button" className="text-button negative" disabled={busy} onClick={()=>void change()}><Trash2 size={15}/> Удалить фото</button>}
      {error && <p className="error" role="alert">{error}</p>}
    </div>
    {selected && <PhotoCrop file={selected} busy={busy} onSave={change} onClose={()=>setSelected(undefined)}/>}
  </section>;
}
