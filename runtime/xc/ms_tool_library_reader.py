"""Offline, evidence-conservative parser for the observed MS tool libraries, V6/V9 and hash-qualified V1/V3.

No NX, DLL loading, pickle, eval, licensing or third-party packages. Unknown
physical fields stay null; raw bytes and absolute offsets are preserved.
The record layout is empirically supported, not a vendor specification.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path


class FormatError(ValueError):
    pass


class Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def take(self, n):
        start = self.pos
        if n < 0 or start + n > len(self.data):
            raise FormatError(f'truncated field at 0x{start:x}: need {n}')
        self.pos += n
        return self.data[start:self.pos]

    def field(self, fmt):
        start = self.pos
        return {'offset': start, 'value': struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]}

    def integer(self):
        return self.field('<i')

    def string(self):
        start = self.pos
        n = self.take(1)[0]
        # Only the short ANSI representation is established by these samples.
        if n == 255:
            raise FormatError(f'unverified extended string prefix at 0x{start:x}')
        raw = self.take(n)
        try:
            value = raw.decode('gb18030', errors='strict')
        except UnicodeDecodeError as exc:
            raise FormatError(f'invalid GB18030 at 0x{start:x}') from exc
        return {'offset': start, 'byte_length': n, 'value': value, 'raw_hex': raw.hex()}


# Geometry-only import of the installed legacy files. No synthetic V6 bytes.
# Constrain the legacy layouts to samples with verified record boundaries.
_LEGACY={'0a1ca467b11e3be2098ba3edd1ed67b9190597b2139d47a85ec2919216fa51d6': (1,
                                                                      80,
                                                                      '钢料通用刀库'),
 '4e511e6a72863b1f58c296fcc13c38c95e241c5da63c8245d1f4698817534916': (3,
                                                                      48,
                                                                      '石墨电极刀库'),
 '56b5697412ccd76b864e3aaa9decfdd55d8d3e9cd569ab039cc13e116b4cae2d': (3,
                                                                      40,
                                                                      '电极通用刀库'),
 'e2d5da2488c5809d13a86b5583ba81b8f2e5ac92307fead8f8389466aea77bdb': (1,
                                                                      85,
                                                                      '钢料高速机刀库'),
 'f0f83098a14b4aca7fc70c3fb6aec94eb98f90958fb0fbd14408ce05b2c1f35e': (3,
                                                                      51,
                                                                      '电极高速机刀库')}
def _read_legacy(r,version,source):
    import math
    digest=hashlib.sha256(r.data).hexdigest()
    count=r.integer();title=r.string()
    v=version['value']
    if _LEGACY.get(digest)!=(v,count['value'],title['value']):
        raise FormatError('unknown legacy V%d tool layout or contents' % v)
    desc={101:'平底刀',102:'球刀',103:'圆鼻刀',106:'钻头'}
    records=[]
    for idx in range(count['value']):
        start=r.pos
        prefix=r.integer();name=r.string()
        codes=[r.integer() for _ in range(3)]
        code=codes[0]['value']
        kind=r.string();b=r.integer();category=r.string()
        labels=[r.integer() for _ in range(4)]
        if not (name['value'].strip() and desc.get(code)==kind['value'] and
                [a['value'] for a in codes[1:]]==[1,1]):
            raise FormatError('legacy cutter header mismatch')
        geometry=[r.field('<d') for _ in range(8)]
        flutes=r.integer()
        tip=[r.field('<d') for _ in range(3)]
        empty=r.string();legacy_text=r.string()
        diameter,radius,_,_,_,_,length,cut=[x['value'] for x in geometry]
        if not (all(math.isfinite(x['value']) for x in geometry+tip) and 0<cut<=length and diameter>0
                and flutes['value']>0 and all(not x['value']for x in geometry[2:6])
                and [t['value']for t in tip]==[0.,120. if code==106 else 0.,0.]
                and {101:radius==0,102:radius==diameter*.5,103:0<radius<diameter*.5,106:radius==0}[code]):
            raise FormatError('legacy cutter shape requires review')
        # Expose common fields by their normalized keys. Absent physical quantities
        # have NO file offset and are explicitly distinguished from measured zero.
        fields={'1B0':geometry[0],'1D0':geometry[1],'268':geometry[6],'2B0':geometry[7],
                '2B8':flutes,'230':tip[1]}
        for key in ('1B8','228','240','248','250','260','2A8','2F0'):
            fields[key]=dict(value=0 if key=='2F0' else 0.,offset=None,origin='absent_in_legacy')
        tail=r.pos;children=[]
        if v==1:
            r.take(2121)
            n=dict(value=0,offset=None,origin='no_decoded_child_table')
        else:
            if r.take(21)!=bytes(21):raise FormatError('legacy V3 optional fields changed')
            n=r.integer()
            if not 0<=n['value']<=(len(r.data)-r.pos)//69:raise FormatError('legacy V3 row count')
            for _ in range(n['value']):
                pos=r.pos;sub=r.integer();label=r.string();p=r.pos;raw=r.take(64)
                children.append(dict(offset=pos,end_offset=r.pos,code=sub,label=label,numeric_offset=p,numeric_raw_hex=raw.hex()))
        records.append(dict(index=idx,offset=start,end_offset=r.pos,name=name,prefix=prefix,
            integers_a=codes,strings_a=[kind,empty],integer_b=b,category_text=category,integers_b=labels,
            fields_by_memory_offset=fields,child_count=n,children=children,
            legacy=dict(version=v,description=kind['value'],register_values=[i['value']for i in labels[1:]],
                text=legacy_text,unmapped_offset=tail,unmapped_sha256=hashlib.sha256(r.data[tail:r.pos]).hexdigest(),
                source_sha256=digest,child_parameters_verified=False),
            physical_geometry=dict(diameter=geometry[0],corner_radius=geometry[1],length_parameter_1001=geometry[6],
                flute_length=geometry[7],overall_length=geometry[6],type_code=codes[0],
                type_filter_family={101:'milling',102:'ball',103:'bull_nose',106:'drill'}[code],units=None),
            geometry_status='legacy geometry projection only; other strategy fields remain opaque'))
    if r.pos!=len(r.data):raise FormatError('unexpected legacy trailing bytes')
    return dict(schema='ms-tool-library-observed-v%d-raw/1'%v,source=source,sha256=digest,size=len(r.data),
        version_word=version,record_count=count,library_name=title,complete_structural_consumption=True,
        consumed_bytes=r.pos,physical_geometry_verified=False,records=records)

def parse_bytes(data, source=None):
    r = Reader(data)
    version = r.integer()
    if version['value'] in (1,3):return _read_legacy(r,version,source)
    if version['value'] not in (6, 9):
        raise FormatError(f"unsupported version word {version['value']}")
    count = r.integer()
    if not 0 <= count['value'] <= len(data) // 400:
        raise FormatError('invalid record count')
    library_name = r.string()
    catalog_strings = [r.string(), r.string()] if version['value'] == 9 else []
    records = []
    for index in range(count['value']):
        start = r.pos
        prefix = r.integer()
        name = r.string()
        ints_a = [r.integer() for _ in range(3)]
        strings_a = [r.string(), r.string()]
        int_b = r.integer()
        category = r.string()
        ints_b = [r.integer() for _ in range(5)]
        string_b = r.string()
        int_c = r.integer()
        strings_b = [r.string(), r.string()]
        # Shared V6/V9 loader order, RVA 0x2216F0. Keys are destination memory
        # offsets, NEVER file offsets. Each value carries its own file offset.
        fields = {}
        def field(mem, kind):
            value = r.string() if kind == 'S' else r.field({'I': '<i', 'D': '<d', 'B': '<B'}[kind])
            fields[f'{mem:03X}'] = value
            return value
        field(0x150, 'S')
        for mem in [0x190, 0x198]: field(mem, 'D')
        for mem in [0x1A0, 0x1A1, 0x1A2]: field(mem, 'B')
        field(0x1A8, 'D')
        for mem in range(0x1B0, 0x2B1, 8): field(mem, 'D')
        field(0x2B8, 'I')
        for mem in range(0x2C0, 0x2E9, 8): field(mem, 'D')
        field(0x2F0, 'I')
        for mem in range(0x2F8, 0x379, 0x20): field(mem, 'S')
        for mem, kind in [(0x398,'I'), (0x39C,'B'), (0x39D,'B'),
                          (0x3A0,'I'), (0x3A8,'S'), (0x3C8,'D'), (0x3D0,'I')]:
            field(mem, kind)
        def counted_rows(kinds):
            count_field = r.integer()
            minimum = sum({'S':1, 'D':8, 'I':4, 'B':1}[k] for k in kinds)
            if not 0 <= count_field['value'] <= (len(data)-r.pos)//minimum:
                raise FormatError('invalid auxiliary array count')
            rows = []
            for _ in range(count_field['value']):
                rows.append([r.string() if k == 'S' else r.field({'D':'<d','I':'<i','B':'<B'}[k]) for k in kinds])
            return {'count': count_field, 'rows': rows}
        auxiliary_a = counted_rows('DDDD')
        auxiliary_b = counted_rows('SIDDBDBIBI' if version['value'] == 9 else 'SIDDDII')
        child_count = r.integer()
        if not 0 <= child_count['value'] <= (len(data) - r.pos) // 81:
            raise FormatError(f'invalid child count at 0x{child_count["offset"]:x}')
        children = []
        for _ in range(child_count['value']):
            cstart = r.pos
            code = r.integer()
            label = r.string()
            # Preserve numeric payload opaquely until its field semantics are proved.
            numeric_start = r.pos
            numeric = r.take(76)
            children.append({'offset': cstart, 'end_offset': r.pos, 'code': code,
                             'label': label, 'numeric_offset': numeric_start,
                             'numeric_raw_hex': numeric.hex()})
        records.append({'index': index, 'offset': start, 'end_offset': r.pos,
                        'name': name, 'prefix': prefix, 'integers_a': ints_a,
                        'strings_a': strings_a, 'integer_b': int_b,
                        'category_text': category, 'integers_b': ints_b,
                        'string_b': string_b, 'integer_c': int_c, 'strings_b': strings_b,
                        'fields_by_memory_offset': fields,
                        'auxiliary_a': auxiliary_a, 'auxiliary_b': auxiliary_b,
                        'child_count': child_count, 'children': children,
                        'physical_geometry': {'diameter': fields['1B0'], 'corner_radius': fields['1D0'],
                                              'length_parameter_1001': fields['268'], 'flute_length': None,
                                              'overall_length': None, 'type_code': ints_a[0],
                                              'type_filter_family': {101:'milling',102:'ball',103:'bull_nose'}.get(ints_a[0]['value']),
                                              'units': None},
                        'geometry_status': 'partial: diameter/corner radius backed by historical static evidence; length meaning and units unresolved'})
    if r.pos != len(data):
        raise FormatError(f'unparsed trailing bytes at 0x{r.pos:x}: {len(data)-r.pos}')
    return {'schema': 'ms-tool-library-observed-v%d-raw/1' % version['value'], 'source': source,
            'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data),
            'version_word': version, 'record_count': count, 'library_name': library_name,
            **({'catalog_strings': catalog_strings} if catalog_strings else {}),
            'complete_structural_consumption': True, 'consumed_bytes': r.pos,
            'physical_geometry_verified': False, 'records': records}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path)
    ap.add_argument('--output', type=Path, help='optional output; otherwise print JSON')
    args = ap.parse_args()
    result = parse_bytes(args.source.read_bytes(), str(args.source.resolve()))
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(payload + '\n', encoding='utf-8')
    else:
        print(payload)


if __name__ == '__main__':
    main()
