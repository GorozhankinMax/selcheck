import {useEffect,useRef,useState} from 'react';
import {Printer,Tags,ExternalLink,X} from 'lucide-react';
import {api,Row} from './api';

export function PdfPages({url,ticket,onReady}:{url:string;ticket:string;onReady?:(ready:boolean)=>void}) {
  const host=useRef<HTMLDivElement>(null);
  const [error,setError]=useState('');
  useEffect(()=>{
    const controller=new AbortController();let disposed=false;let destroy:(()=>void)|undefined;
    onReady?.(false);setError('');host.current?.replaceChildren();
    async function render(){
      const response=await fetch(url,{headers:{'X-Label-Ticket':ticket},signal:controller.signal,cache:'no-store'});
      if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(data.detail||'Не удалось открыть этикетки');}
      const bytes=await response.arrayBuffer();
      const pdfjs=await import('pdfjs-dist/legacy/build/pdf.mjs');
      const worker=await import('pdfjs-dist/legacy/build/pdf.worker.min.mjs?url');
      pdfjs.GlobalWorkerOptions.workerSrc=worker.default;
      if(disposed)return;
      const task=pdfjs.getDocument({data:bytes});
      destroy=()=>{void task.destroy();};
      const pdf=await task.promise;
      if(pdf.numPages>100)throw new Error('В документе слишком много страниц');
      for(let i=1;i<=pdf.numPages;i++){
        if(disposed)return;
        const page=await pdf.getPage(i);const size=page.getViewport({scale:1});
        const viewport=page.getViewport({scale:Math.min(4,2400/Math.max(size.width,size.height))});
        const canvas=document.createElement('canvas');canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
        const wrapper=document.createElement('section');wrapper.className='label-paper';
        wrapper.style.width=`${size.width/72*25.4}mm`;wrapper.style.height=`${size.height/72*25.4}mm`;
        wrapper.style.page=`labelpage${i}`;
        wrapper.setAttribute('aria-label',`Страница ${i} из ${pdf.numPages}`);
        canvas.setAttribute('role','img');canvas.setAttribute('aria-label',`Этикетка, страница ${i}`);
        wrapper.append(canvas);host.current?.append(wrapper);
        await page.render({canvas,viewport,intent:'print'}).promise;
        const style=document.createElement('style');style.textContent=`@media print {@page labelpage${i} {size:${size.width/72*25.4}mm ${size.height/72*25.4}mm;margin:0}${i===1?`@page {size:${size.width/72*25.4}mm ${size.height/72*25.4}mm;margin:0}`:''}}`;host.current?.append(style);
      }
      if(!disposed)onReady?.(true);
    }
    void render().catch(e=>{if(!disposed&&!controller.signal.aborted)setError(e.message||'Не удалось показать PDF');});
    return ()=>{disposed=true;controller.abort();destroy?.();};
  },[url,ticket,onReady]);
  return <>{error&&<p className="error" role="alert">{error}</p>}<div ref={host} className="label-pages"/></>;
}

export function PrintLabelsPage(){
  const [ready,setReady]=useState(false);
  const id=location.pathname.split('/').pop();const ticket=new URLSearchParams(location.hash.slice(1)).get('ticket')||'';
  return <main className="label-print-page"><header className="label-print-tools"><h1>Печать этикеток</h1><p>Печатайте в масштабе 100%, без полей и колонтитулов. Выберите бумагу, соответствующую этикетке.</p><button className="primary" disabled={!ready} onClick={()=>window.print()}><Printer size={18}/>{ready?'Распечатать':'Подготовка страниц…'}</button><small>Если окно печати не открывается внутри Telegram, откройте эту страницу в Safari или Chrome.</small></header><PdfPages url={`/api/labels/${id}/pdf`} ticket={ticket} onReady={setReady}/></main>;
}

export function LabelsButton({order,compact=false}:{order:Row;compact?:boolean}){
  const [opened,setOpened]=useState(false);
  if(!['ozon','yandex'].includes(order.sync_source))return null;
  return <><button type="button" className={compact?'icon-button':'secondary'} aria-label="Этикетки" onClick={()=>setOpened(true)}><Tags size={18}/>{!compact&&'Этикетки'}</button>{opened&&<LabelsDialog order={order} onClose={()=>setOpened(false)}/>}</>;
}

function LabelsDialog({order,onClose}:{order:Row;onClose:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [kind,setKind]=useState(order.sync_source==='ozon'?'combined':'shipment');
  const [layout,setLayout]=useState('compact');
  const [document,setDocument]=useState<Row>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const active=useRef(true);
  useEffect(()=>{active.current=true;dialog.current?.showModal();return()=>{active.current=false;};},[]);
  useEffect(()=>{
    if(document?.state!=='pending')return;
    let cancelled=false;let timer:ReturnType<typeof setTimeout>;let tries=0;
    async function poll(){
      try{const result=await api(`/labels/${document!.id}`);if(cancelled)return;setDocument(result);if(result.state==='pending'&&++tries<20)timer=setTimeout(poll,3000);else if(result.state==='pending')setError('Файл ещё формируется. Нажмите «Проверить готовность» чуть позже.');}
      catch(e){if(!cancelled)setError((e as Error).message);}
    }
    timer=setTimeout(poll,2000);return()=>{cancelled=true;clearTimeout(timer);};
  },[document?.id,document?.state]);
  async function generate(){
    setBusy(true);setError('');setDocument(undefined);
    try{const result=await api(`/orders/${order.id}/labels`,{method:'POST',body:JSON.stringify({kind,layout})});if(active.current)setDocument(result);}
    catch(e){if(active.current)setError((e as Error).message);}
    finally{if(active.current)setBusy(false);}
  }
  async function check(){try{setError('');const result=await api(`/labels/${document!.id}`);if(active.current)setDocument(result);}catch(e){if(active.current)setError((e as Error).message);}}
  function openPrint(){
    const url=new URL(document!.print_url,location.origin).href;
    const tg=(window as any).Telegram?.WebApp;
    if(tg?.openLink)tg.openLink(url);else window.open(url,'_blank','noopener,noreferrer');
  }
  return <dialog ref={dialog} className="labels-dialog" aria-labelledby={`label-title-${order.id}`} onCancel={e=>{e.preventDefault();onClose();}}>
    <div className="modal-head"><h2 id={`label-title-${order.id}`}>Этикетки</h2><button className="icon-button" aria-label="Закрыть этикетки" onClick={onClose}><X/></button></div>
    <p className="muted">Комплект на всё отправление маркетплейса, включая все товары и коробки.</p>
    <div className="labels-options"><label>Что печатать<select value={kind} disabled={busy} onChange={e=>{setKind(e.target.value);setDocument(undefined);setError('');}}><option value="shipment">Этикетка отправления</option>{order.sync_source==='ozon'&&<><option value="products">Штрихкоды товаров</option><option value="combined">Весь комплект</option></>}</select></label>
    <label>Бумага<select value={layout} disabled={busy} onChange={e=>{setLayout(e.target.value);setDocument(undefined);setError('');}}><option value="compact">Лента этикеток</option><option value="a4">Лист A4</option></select></label></div>
    <button className="secondary" disabled={busy} onClick={()=>void generate()}>{busy?'Получение этикеток…':'Сформировать'}</button>
    {document?.state==='pending'&&<p role="status">Озон формирует этикетки…</p>}
    {(error||document?.error)&&<p className="error" role="alert">{error||document?.error}</p>}
    {document?.state==='pending'&&error&&<button className="secondary" onClick={()=>void check()}>Проверить готовность</button>}
    {document?.state==='ready'&&<><p className="labels-number">Отправление {document.number}</p><button className="primary" onClick={openPrint}><ExternalLink size={17}/>Открыть для печати</button><small className="muted">Ссылка действует 30 минут. Сохранять файл вручную не нужно.</small><PdfPages key={document.id} url={document.pdf_url} ticket={document.ticket}/></>}
  </dialog>;
}
