from types import SimpleNamespace as Row
from api.services.delivery import calculate, weight
import pytest

def items():
    return [Row(id=1,weight_g=140,length_mm=260,width_mm=30,height_mm=135,quantity=100,unit_cny_minor=2500),Row(id=2,weight_g=360,length_mm=310,width_mm=30,height_mm=160,quantity=100,unit_cny_minor=5000)]

def test_example_conserves_payment():
    result=calculate(items(),dict(total_usd="90",insurance_usd="15",packaging_usd="5",delivery="7500"))
    assert result["parts_minor"] == [583333,125000,41667]
    assert sum(sum(x[k] for k in ["freight_minor","insurance_minor","packaging_minor"]) for x in result["items"]) == 750000
    assert result["items"][0]["insurance_minor"] == 41667
    assert abs(result["items"][0]["packaging_minor"]-result["items"][1]["packaging_minor"]) <= 1

def test_invalid_invoice():
    with pytest.raises(ValueError):
        calculate(items(),dict(total_usd="10",insurance_usd="15",packaging_usd="5",delivery="7500"))

def test_density_tariffs():
    a,b=items()
    assert float(weight(a)) == 40.6
    assert float(weight(b)) == 79.2
    b.width_mm=80
    assert float(weight(b)) == 126.976
