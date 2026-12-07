import io
from datetime import timedelta
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from tests.test_api import setup
from api.db.models import Order, LabelDocument, Movement, Cash
from api.services.common import stamp
from api.services import labels
from sqlalchemy import select,func


def pdf(pages=1):
    out=io.BytesIO();c=canvas.Canvas(out,pagesize=(164,113))
    for _ in range(pages):c.drawString(10,30,'Official marketplace label');c.showPage()
    c.save();return out.getvalue()


def order(sessions,source):
    with sessions.begin() as db:
        o=Order(account_id=1 if source=='ozon' else 2,sync_source=source,
                external_order_id='2681614/123-1/350/0' if source=='ozon' else 'yandex/149132841/65753901251/offer/0',
                ordered_at=stamp(),original_minor=1000,internal_status='RESERVED')
        db.add(o);db.flush();return o.id


def test_yandex_document_auth_ticket_expiry_and_no_ledger_changes(setup,monkeypatch):
    client,admin,nurik,sessions=setup;oid=order(sessions,'yandex')
    def remote(source,method,path,body=None,params=None,binary=False):
        if path.endswith('/labels/data'):return {'result':{'orderId':65753901251,'placesNumber':1,'parcelBoxLabels':[{'boxId':1,'fulfilmentId':'65753901251-1'}]}}
        if path.endswith('/labels'):return pdf()
        return {'order':{'status':'PROCESSING'}}
    monkeypatch.setattr(labels,'remote',remote)
    with sessions() as db:before=[db.scalar(select(func.count()).select_from(t)) for t in (Movement,Cash)]
    assert client.post(f'/api/orders/{oid}/labels',json={}).status_code==401
    r=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'shipment','layout':'compact'})
    assert r.status_code==200,r.text
    doc=r.json();assert doc['state']=='ready' and '#ticket=' in doc['print_url']
    assert client.get(doc['pdf_url']).status_code==410
    assert client.get(doc['pdf_url'],headers={'X-Label-Ticket':doc['ticket']+'x'}).status_code==410
    response=client.get(doc['pdf_url'],headers={'X-Label-Ticket':doc['ticket']})
    assert response.status_code==200 and response.content.startswith(b'%PDF')
    assert response.headers['cache-control']=='no-store' and response.headers['content-disposition'].startswith('inline')
    assert client.get('/api/labels/'+doc['id'],headers=nurik).status_code==410
    with sessions.begin() as db:
        assert before==[db.scalar(select(func.count()).select_from(t)) for t in (Movement,Cash)]
        assert db.get(Order,oid).internal_status=='RESERVED'
        db.get(LabelDocument,doc['id']).expires_at=stamp()-timedelta(seconds=1)
    assert client.get(doc['pdf_url'],headers={'X-Label-Ticket':doc['ticket']}).status_code==410


def test_yandex_missing_boxes_and_partial_document_rejected(setup,monkeypatch):
    client,admin,_,sessions=setup;oid=order(sessions,'yandex')
    def remote(source,method,path,body=None,params=None,binary=False):
        if path.endswith('/labels/data'):return {'result':{'orderId':65753901251,'placesNumber':2,'parcelBoxLabels':[{'boxId':1,'fulfilmentId':'65753901251-1'},{'boxId':2,'fulfilmentId':'65753901251-2'}]}}
        if path.endswith('/labels'):return pdf(1)
        return {'order':{'status':'PROCESSING'}}
    monkeypatch.setattr(labels,'remote',remote)
    r=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'shipment'})
    assert r.status_code==422 and 'коробок' in r.json()['detail']


def test_ozon_async_combined_quantity_and_partial_failure(setup,monkeypatch):
    client,admin,_,sessions=setup;oid=order(sessions,'ozon');monkeypatch.setenv('OZON_CLIENT_ID','2681614')
    status={'value':'processing','partial':False};calls=[]
    def remote(source,method,path,body=None,params=None,binary=False):
        calls.append(path)
        if path.endswith('/fbs/get'):return {'result':{'posting_number':'123-1','status':'awaiting_deliver','products':[{'sku':350,'offer_id':'bag','quantity':2,'name':'Сумка Aer'}]}}
        if path.endswith('/info/list'):return {'items':[{'offer_id':'bag','barcodes':['OZN3503204037']}]}
        if path.endswith('/create'):return {'tasks':[{'task_id':77,'task_type':'small_label'}]}
        return {'status':status['value'],'file_url':'https://cdn1.ozone.ru/file.pdf','printed_postings_count':1,'unprinted_postings':['123-1'] if status['partial'] else []}
    monkeypatch.setattr(labels,'remote',remote);monkeypatch.setattr(labels,'fetch_pdf',lambda url:pdf())
    result=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'combined','layout':'compact'})
    assert result.status_code==200,result.text
    doc=result.json();assert doc['state']=='pending'
    again=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'combined','layout':'compact'}).json()
    assert again['id']==doc['id'] and calls.count('/v3/posting/fbs/package-label/create')==1
    assert client.get('/api/labels/'+doc['id'],headers=admin).json()['state']=='pending'
    status['value']='completed'
    ready=client.get('/api/labels/'+doc['id'],headers=admin).json();assert ready['state']=='ready'
    data=client.get(ready['pdf_url'],headers={'X-Label-Ticket':ready['ticket']}).content
    reader=PdfReader(io.BytesIO(data));assert len(reader.pages)==3
    assert 'OZN3503204037' in reader.pages[1].extract_text()
    assert 'Сумка' in reader.pages[1].extract_text()
    status['partial']=True
    new=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'shipment'}).json()
    assert client.get('/api/labels/'+new['id'],headers=admin).json()['state']=='error'


def test_layout_real_yandex_rotation_and_barcode_a4():
    source=pdf();reader=PdfReader(io.BytesIO(source));writer=__import__('pypdf').PdfWriter();page=writer.add_page(reader.pages[0]);page.rotate(90)
    buffer=io.BytesIO();writer.write(buffer)
    product=labels.product_pdf([{'name':'Сумка','barcode':'OZN3503204037','quantity':2}],'123-1')
    combined=PdfReader(io.BytesIO(labels.combine([buffer.getvalue(),product],'compact')))
    assert len(combined.pages)==3 and float(combined.pages[0].mediabox.width)==113
    a4=PdfReader(io.BytesIO(labels.combine([product],'a4')))
    assert len(a4.pages)==1 and abs(float(a4.pages[0].mediabox.width)-210*labels.MM)<.01
    assert a4.pages[0].extract_text().count('OZN3503204037')==2


def test_pdf_validation_and_remote_download_host():
    from fastapi import HTTPException
    for data in (b'<html>error</html>',b'%PDF broken'):
        with pytest.raises(HTTPException):labels.read_pdf(data)
    for url in ('http://cdn1.ozone.ru/file','https://127.0.0.1/a','https://ozone.ru.evil.test/a','https://user@cdn1.ozone.ru/file'):
        with pytest.raises(HTTPException):labels.fetch_pdf(url)




def test_ozon_unassembled_order_does_not_get_shipped_by_label_request(setup,monkeypatch):
    client,admin,_,sessions=setup;oid=order(sessions,'ozon');monkeypatch.setenv('OZON_CLIENT_ID','2681614')
    calls=[]
    def remote(source,method,path,body=None,params=None,binary=False):
        calls.append(path)
        if path.endswith('/fbs/get'):return {'result':{'posting_number':'123-1','status':'awaiting_packaging','products':[{'sku':350,'offer_id':'bag','quantity':1,'name':'Сумка'}]}}
        if path.endswith('/info/list'):return {'items':[{'offer_id':'bag','barcodes':['OZN3503204037']}]}
        raise AssertionError('Unexpected marketplace mutation or job: '+path)
    monkeypatch.setattr(labels,'remote',remote)
    r=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'shipment'})
    assert r.status_code==422 and 'Сначала соберите' in r.json()['detail']
    doc=client.post(f'/api/orders/{oid}/labels',headers=admin,json={'kind':'products','layout':'a4'}).json()
    assert doc['state']=='ready'
    with sessions.begin() as db:db.get(Order,oid).internal_status='CANCELLED'
    assert client.get(doc['pdf_url'],headers={'X-Label-Ticket':doc['ticket']}).status_code==409
