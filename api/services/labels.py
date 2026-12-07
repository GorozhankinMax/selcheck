"""Read marketplace labels; never collect, ship or change accounting orders."""
import io, os, re, hashlib, hmac
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.graphics.barcode import createBarcodeDrawing
from api import auth
from api.db.models import LabelDocument, Order, User
from api.services.common import stamp

MAX_BYTES = 12 * 1024 * 1024
MM = 72 / 25.4
FORMATS = {'compact':'A9_HORIZONTALLY','a4':'A4'}


def fail(message):
    raise HTTPException(422, message)


def remote(source, method, path, body=None, params=None, binary=False):
    if source == 'ozon':
        if not os.getenv('OZON_API_KEY') or not os.getenv('OZON_CLIENT_ID'):
            fail('Не настроен доступ к Озону')
        origin='https://api-seller.ozon.ru'
        headers={'Api-Key':os.environ['OZON_API_KEY'],'Client-Id':os.environ['OZON_CLIENT_ID']}
    else:
        if not os.getenv('YANDEX_API_KEY'): fail('Не настроен доступ к Яндексу')
        origin='https://api.partner.market.yandex.ru';headers={'Api-Key':os.environ['YANDEX_API_KEY']}
    try:
        with httpx.Client(timeout=25) as client:
            response=client.request(method,origin+path,headers=headers,json=body,params=params)
        if response.status_code in (401,403): fail('Маркетплейс не разрешил доступ к этикеткам. Проверьте права API-ключа.')
        if response.status_code in (420,429): raise HTTPException(429,'Лимит запросов маркетплейса. Повторите позже.')
        if response.status_code != 200:
            fail('Этикетка пока недоступна у маркетплейса. Проверьте, собран ли заказ и не отменён ли он.')
        if len(response.content)>MAX_BYTES: fail('Слишком большой документ этикеток')
        if binary:return response.content
        data=response.json()
        if not isinstance(data,dict):raise ValueError()
        return data
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,'Не удалось получить этикетки. Повторите позже.') from None


def read_pdf(data):
    if not data or len(data)>MAX_BYTES or not data.startswith(b'%PDF'): fail('Маркетплейс не вернул корректный PDF')
    try:
        pdf=PdfReader(io.BytesIO(data))
        if pdf.is_encrypted or not 1<=len(pdf.pages)<=100: raise ValueError()
        for page in pdf.pages:
            if not (10<float(page.mediabox.width)<=1500 and 10<float(page.mediabox.height)<=1500): raise ValueError()
        return pdf
    except Exception:
        fail('Не удалось прочитать PDF этикеток')


def fetch_pdf(url):
    target=urlsplit(url)
    host=(target.hostname or '').lower()
    if target.scheme!='https' or target.username or target.password or target.port not in (None,443) or not any(host.endswith('.'+domain) for domain in ('ozon.ru','ozone.ru','ozonusercontent.com')):
        fail('Озон вернул неподдерживаемый адрес файла этикеток')
    try:
        with httpx.Client(timeout=25,follow_redirects=False) as client:
            with client.stream('GET',url) as response:
                if response.status_code!=200: fail('Ссылка на этикетку Озона недоступна. Сформируйте её заново.')
                content=bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content)>MAX_BYTES: fail('Слишком большой документ этикеток')
        read_pdf(bytes(content));return bytes(content)
    except httpx.HTTPError:
        raise HTTPException(502,'Не удалось получить файл этикеток Озона') from None


def product_pdf(items, number):
    name='LabelNoto'
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name,str(Path(__file__).parents[1]/'assets/NotoSans-Regular.ttf')))
    result=io.BytesIO();pdf=canvas.Canvas(result,pagesize=(58*MM,40*MM))
    count=0
    for item in items:
        code=item['barcode'];quantity=item['quantity']
        if not re.fullmatch(r'[\x20-\x7e]{1,60}',code): fail('Неподдерживаемый формат штрихкода товара')
        drawing=createBarcodeDrawing('Code128',value=code,barWidth=.25*MM,barHeight=14*MM,humanReadable=False)
        if drawing.width>54*MM: fail('Штрихкод товара не помещается на этикетке 58 × 40 мм')
        for _ in range(quantity):
            count+=1
            if count>100: fail('В одном комплекте допускается до 100 товарных этикеток')
            words=item['name'].split();lines=['']
            for word in words:
                trial=(lines[-1]+' '+word).strip()
                if pdfmetrics.stringWidth(trial,name,6.5)>53*MM and lines[-1]:lines.append(word)
                else:lines[-1]=trial
            pdf.setFont(name,6.5)
            for i,line in enumerate(lines[:2]):pdf.drawString(2.5*MM,(36-i*3)*MM,line[:80])
            drawing.drawOn(pdf,(58*MM-drawing.width)/2,12*MM)
            pdf.setFont(name,8);pdf.drawCentredString(29*MM,8*MM,code)
            pdf.setFont(name,5);pdf.drawCentredString(29*MM,3*MM,str(number))
            pdf.showPage()
    pdf.save();return result.getvalue()


def combine(documents, layout):
    writer=PdfWriter()
    for data in documents:
        reader=read_pdf(data)
        for page in reader.pages:
            page=writer.add_page(page)
            page.transfer_rotation_to_content()
            # Marketplace JavaScript/actions are never copied to our print file.
            for key in ('/Annots','/AA'):page.pop(key,None)
    if layout=='a4':
        tiled=PdfWriter();sheet=None;x=y=row_height=0
        for page in writer.pages:
            width,height=float(page.mediabox.width),float(page.mediabox.height)
            if width>194*MM or height>281*MM:
                if (abs(width-210*MM)<2*MM and abs(height-297*MM)<2*MM) or (abs(width-297*MM)<2*MM and abs(height-210*MM)<2*MM):
                    tiled.add_page(page);sheet=None;continue
                fail('Этикетка не помещается на A4 без изменения масштаба')
            if sheet is None:
                sheet=tiled.add_blank_page(210*MM,297*MM);x=8*MM;y=289*MM;row_height=0
            if x+width>202*MM:x=8*MM;y-=row_height+4*MM;row_height=0
            if y-height<8*MM:
                sheet=tiled.add_blank_page(210*MM,297*MM);x=8*MM;y=289*MM;row_height=0
            sheet.merge_transformed_page(page,Transformation().translate(x,y-height))
            x+=width+4*MM;row_height=max(row_height,height)
        writer=tiled
    result=io.BytesIO();writer.write(result);return result.getvalue()


def prepare(order, kind, layout):
    if kind not in ('shipment','products','combined') or layout not in FORMATS:fail('Выберите тип этикеток и формат печати')
    parts=(order.external_order_id or '').split('/')
    if order.sync_source=='yandex' and len(parts)>=3 and parts[0]=='yandex' and parts[1].isdigit() and parts[2].isdigit():
        if kind!='shipment': fail('Товарные штрихкоды доступны для Озона')
        campaign,number=parts[1:3]
        current=remote('yandex','GET',f'/v2/campaigns/{campaign}/orders/{number}').get('order',{})
        if current.get('status')!='PROCESSING':fail('Этикетки доступны для заказов Яндекса в обработке')
        info=remote('yandex','GET',f'/v2/campaigns/{campaign}/orders/{number}/delivery/labels/data').get('result',{})
        boxes=info.get('parcelBoxLabels',[])
        if (str(info.get('orderId'))!=number or not boxes or len(boxes)!=info.get('placesNumber')
            or any(not box.get('boxId') or not box.get('fulfilmentId') for box in boxes)
            or len({box['boxId'] for box in boxes})!=len(boxes)):
            fail('Яндекс ещё не подготовил коробки заказа')
        data=remote('yandex','GET',f'/v2/campaigns/{campaign}/orders/{number}/delivery/labels',params={'format':FORMATS[layout]},binary=True)
        pdf=read_pdf(data)
        if layout=='compact' and len(pdf.pages)!=len(boxes):fail('Количество ярлыков Яндекса не совпало с количеством коробок')
        return {'source':'yandex','number':number,'kind':kind,'layout':layout,'boxes':len(boxes)},combine([data],'compact')
    if order.sync_source!='ozon' or len(parts)<2 or parts[0]!=os.getenv('OZON_CLIENT_ID'):fail('У заказа нет подтверждённой связи с маркетплейсом')
    number=parts[1]
    current=remote('ozon','POST','/v3/posting/fbs/get',{'posting_number':number}).get('result',{})
    if current.get('posting_number')!=number:fail('Озон вернул другое отправление')
    if current.get('status') not in ('awaiting_packaging','awaiting_deliver'):fail('Отправление Озона уже отгружено или отменено')
    context={'source':'ozon','number':number,'kind':kind,'layout':layout,'items':[],
             'contents':sorted((str(i.get('sku')),int(i['quantity'])) for i in current.get('products',[]))}
    if kind in ('products','combined'):
        products=current.get('products',[])
        info=remote('ozon','POST','/v3/product/info/list',{'sku':[str(i['sku']) for i in products]}).get('items',[])
        for item in products:
            matches=[p for p in info if p.get('offer_id')==item.get('offer_id')]
            codes=matches[0].get('barcodes',[]) if len(matches)==1 else []
            codes=[code for code in codes if isinstance(code,str) and code.strip()]
            if not codes:fail('У товара '+str(item.get('name',''))+' нет доступного штрихкода Озона')
            qty=int(item['quantity'])
            if not 1<=qty<=100:fail('Проверьте количество товаров в отправлении')
            context['items'].append({'name':item.get('name') or item['offer_id'],'barcode':codes[0],'quantity':qty})
        if not context['items']:fail('В отправлении нет товаров')
    if kind=='products':return context,combine([product_pdf(context['items'],number)],layout)
    if current.get('status')!='awaiting_deliver':fail('Сначала соберите заказ в Озоне. После сборки станет доступна этикетка отправления.')
    result=remote('ozon','POST','/v3/posting/fbs/package-label/create',{'posting_numbers':[number]})
    tasks=result.get('tasks',result.get('result',{}).get('tasks',[]))
    small=[task for task in tasks if task.get('task_type')=='small_label']
    chosen=small or tasks
    if not chosen or any(not task.get('task_id') for task in chosen):fail('Озон не создал задание на этикетку')
    context['tasks']=[{'task_id':task['task_id']} for task in chosen]
    return context,None


def finish(context):
    current=remote('ozon','POST','/v3/posting/fbs/get',{'posting_number':context['number']}).get('result',{})
    contents=sorted([str(i.get('sku')),int(i['quantity'])] for i in current.get('products',[]))
    if current.get('status')!='awaiting_deliver' or contents!=[list(i) for i in context['contents']]:
        fail('Отправление изменилось. Сформируйте этикетки заново.')
    files=[]
    for task in context['tasks']:
        raw=remote('ozon','POST','/v2/posting/fbs/package-label/get',{'task_id':task['task_id']})
        result=raw.get('result',raw)
        if result.get('error') or result.get('unprinted_postings') or result.get('status') in ('error','failed'):fail('Озон не смог сформировать полный комплект этикеток. Повторите позже.')
        if result.get('status')!='completed':return None
        if result.get('printed_postings_count') not in (None,1):fail('Количество отправлений в файле Озона не совпало с запросом')
        if not result.get('file_url'):fail('Озон не вернул файл этикетки')
        files.append(fetch_pdf(result['file_url']))
    if context['kind']=='combined':files.append(product_pdf(context['items'],context['number']))
    return combine(files,context['layout'])


def signature(doc):
    return hmac.new(auth.signing_key(),f'label:{doc.id}:{doc.actor_id}:{int(stamp(doc.expires_at).timestamp())}'.encode(),hashlib.sha256).hexdigest()


def authorize_ticket(db, doc, ticket):
    if not doc or stamp(doc.expires_at)<=stamp() or not hmac.compare_digest(signature(doc),ticket):raise HTTPException(410,'Ссылка на печать истекла. Откройте этикетки заново в SelCheck.')
    user=db.get(User,doc.actor_id)
    if not user or not user.active:raise HTTPException(403,'Доступ закрыт')
    order=db.get(Order,doc.order_id)
    if not order or order.internal_status!=doc.context.get('order_state',order.internal_status):
        raise HTTPException(409,'Статус заказа изменился. Откройте этикетки заново в SelCheck.')


def response(doc):
    return {'id':doc.id,'state':doc.state,'error':doc.error,'number':doc.context['number'],'source':doc.context['source'],
            'ticket':signature(doc) if doc.state=='ready' else None,
            'pdf_url':f'/api/labels/{doc.id}/pdf' if doc.state=='ready' else None,
            'print_url':f'/print-labels/{doc.id}#ticket={signature(doc)}' if doc.state=='ready' else None}
