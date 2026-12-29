"""Original and translated NX names must resolve to the same unambiguous CSV precursor."""
from types import SimpleNamespace
import pytest
from WorkbenchCsvPocket import _reference_operation


STAGE=dict(line=1128,csv_sha256='table',row_sha256='row',native_sha256='template')


class Operation:
    def __init__(self,tag,name='Rough（开粗）',group=31):
        self.Tag=tag
        self.Name=name
        self.group=group
        self.data=dict(XC_CSV_FEATURE='F1',XC_CSV_LINE='1128',XC_CSV_TABLE='table',
                       XC_CSV_HASH='row',XC_CSV_TEMPLATE='template',XC_CSV_TOOL='tool')

    def GetStringUserAttribute(self,key,index):
        assert index==-1
        return self.data[key]

    def GetParent(self,view):
        assert view=='program'
        return SimpleNamespace(Tag=self.group)


def resolve(*ops):
    return _reference_operation(ops,Operation(22),'program','F1',STAGE,'tool')


@pytest.mark.parametrize('name',['CV_001_01','Rough（开粗）','Renamed'])
def test_uses_source_not_name(name):
    item=Operation(10,name)
    unrelated=Operation(11,'CV_001_01')
    unrelated.data.clear()
    assert resolve(unrelated,Operation(12,group=99),Operation(22),item) is item


@pytest.mark.parametrize('field',list(Operation(0).data))
def test_wrong_or_missing_source_is_rejected(field):
    item=Operation(10,'CV_001_01')
    item.data[field]='changed'
    with pytest.raises(ValueError,match='清角前序'):
        resolve(item)
    del item.data[field]
    with pytest.raises(ValueError,match='清角前序'):
        resolve(item)


def test_no_fallback_to_other_groups_self_or_duplicate():
    with pytest.raises(ValueError,match='清角前序'):
        resolve(Operation(22),Operation(11,group=32))
    with pytest.raises(ValueError,match='清角前序'):
        resolve(Operation(10),Operation(11))
