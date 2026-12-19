"""Read-only catalog view. V9 uses the local 0x2216F0 layout, never a V6 conversion."""
import math
from collections import defaultdict
from ms_tool_library_reader import Reader, FormatError, parse_bytes


def read_catalog(data, *, classifications=None, details=None):
    r = Reader(data)
    version = r.integer()['value']
    if version in (1, 3, 6):
        original = parse_bytes(data)
        return [(t['name']['value'], t['physical_geometry']['diameter']['value'],
                 t['integers_a'][0]['value'], t['child_count']['value']) for t in original['records']]
    if version != 9:
        raise FormatError('未适配刀库版本 V%d' % version)

    def take(layout):
        values = []
        for k in layout:
            val = r.string() if k == 'S' else r.field({'D':'<d','I':'<i','B':'<B'}[k])
            values.append(val['value'])
        return values

    def count(minimum):
        n = r.integer()['value']
        if not 0 <= n <= (len(data)-r.pos)//minimum:
            raise FormatError('刀库记录数量异常，偏移 %d' % (r.pos-4))
        return n

    n = count(400)
    take('SSS')  # library name and two additional catalog strings since V8
    records = []
    for _ in range(n):
        record_offset=r.pos
        name_offset=r.pos+4
        _, name, kind = take('ISI')
        sub = take('IISSISIIIIISISSS')
        if classifications is not None:
            classifications.setdefault(name,[]).append((kind,sub[0],sub[1],sub[3]))
        take('DDBBBD')
        diameter_offset=r.pos
        geometry=take('D'*33)
        diameter = geometry[0]  # +1B0, no implicit unit conversion
        if details is not None: details.append(dict(name=name,name_offset=name_offset,diameter_offset=diameter_offset,geometry=geometry,record_offset=record_offset))
        take('I'+'D'*6+'ISSSSSIBBISDI')
        for _ in range(count(32)):
            take('DDDD')
        for _ in range(count(40)):
            take('SIDDBDBIBI')  # V9 expanded table, distinct from V6
        children = count(81)
        for _ in range(children):
            take('IS'+'D'*8+'III')
        if not name.strip() or not math.isfinite(diameter) or diameter < 0:
            raise FormatError('刀具名称或直径字段异常，偏移 %d' % r.pos)
        records.append((name, diameter, kind, children))
    if r.pos != len(data):
        raise FormatError('刀库存在未解析字节 %d' % (len(data)-r.pos))
    return records


def index_tools(records):
    # NX normalizes Latin object names to uppercase. Preserve ambiguity across case variants.
    buckets=defaultdict(list);spellings=set()
    for record in records:
        buckets[record[0].upper()].append(record);spellings.add(record[0])
    result=dict(buckets)
    for spelling in spellings:result[spelling]=buckets[spelling.upper()]
    return result


def describe(index, name):
    if not name or name.startswith('{'):
        return '需按规则选刀'
    hits = index.get(name, [])
    if not hits:
        return '库中未见'
    if len(hits) != 1:
        return '同名 %d 条，需复核' % len(hits)
    return '同名 · 直径字段 %g' % hits[0][1]
