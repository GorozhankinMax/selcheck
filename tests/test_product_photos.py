import io
from tests.test_api import setup
from api.db.models import Product


def test_product_photo_upload_replace_delete_and_auth(setup, monkeypatch):
    from api import main
    objects = {}
    class Storage:
        def put_object(self, **kw): objects[kw["Key"]] = (kw["Body"],kw["ContentType"])
        def get_object(self, **kw):
            body, typ = objects[kw["Key"]]
            return {"Body":io.BytesIO(body),"ContentType":typ}
        def delete_object(self, **kw): objects.pop(kw["Key"],None)
    monkeypatch.setattr(main,"storage",lambda:Storage())
    monkeypatch.setenv("S3_BUCKET","test")
    client, admin, nurik, sessions = setup
    path = "/api/products/1/photo"
    photo = b"\x89PNG\r\n\x1a\nimage"
    assert client.post(path,files={"file":("photo.png",photo)}).status_code==401
    assert client.post(path,headers=admin,files={"file":("bad.svg",b"<svg/>")}).status_code==422
    assert client.post(path,headers=admin,files={"file":("big.png",photo+b"x"*(10*1024*1024))}).status_code==413
    assert client.get(path,headers=admin).status_code==404
    first = client.post(path,headers=nurik,files={"file":("photo.png",photo)})
    assert first.status_code==200,first.text
    key=first.json()["photo_key"]
    assert client.get(path).status_code==401
    response=client.get(path,headers=admin)
    assert response.content==photo and response.headers["content-type"]=="image/png"
    assert response.headers["x-content-type-options"]=="nosniff"
    assert client.get("/api/state",headers=admin).json()["products"][0]["photo_key"]==key
    assert client.post(path,headers=admin,files={"file":("next.jpg",b"\xff\xd8\xffphoto")}).status_code==200
    assert key not in objects and len(objects)==1
    assert client.get(path,params={"version":key},headers=admin).status_code==404
    assert client.delete(path,headers=nurik).status_code==200
    assert not objects and client.get(path,headers=admin).status_code==404
    with sessions() as db: assert db.get(Product,1).photo_key is None
