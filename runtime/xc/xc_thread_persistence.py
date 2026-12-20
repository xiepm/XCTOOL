"""Small hashed native string-array records; no NX imports on module load."""
import hashlib
import json
import uuid

FACE_ID='XCWB_THREAD_ID'
PART_BINDINGS='XCWB_THREAD_BINDINGS_V1'
TOOL_INTENT='XCWB_THREAD_TOOL_V1'
OP_CHAIN='XCWB_THREAD_CHAIN_V1'

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()

def present(obj,title):
    return any(a and a.Title==title for a in obj.GetUserAttributes())

def read(obj,title):
    if not present(obj,title):return None
    header=obj.GetStringUserAttribute(title,0).split(':')
    if len(header)!=3 or header[0]!='v1':raise ValueError('Invalid native thread record header')
    count=int(header[1])
    if not 1<=count<=1024:raise ValueError('Invalid native thread record length')
    text=''.join(obj.GetStringUserAttribute(title,i) for i in range(1,count+1))
    if hashlib.sha256(text.encode('utf8')).hexdigest()!=header[2]:raise ValueError('Native thread record hash changed')
    return json.loads(text)

def write(obj,title,value,nx):
    text=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    chunks=[text[i:i+240] for i in range(0,len(text),240)]
    if not 1<=len(chunks)<=1024:raise ValueError('Native thread record exceeds bounded storage')
    if present(obj,title):obj.DeleteUserAttribute(nx.NXObject.AttributeType.String,title,True,nx.Update.Option.Now)
    header='v1:%d:%s'%(len(chunks),hashlib.sha256(text.encode('utf8')).hexdigest())
    obj.SetUserAttribute(title,0,header,nx.Update.Option.Now)
    for i,chunk in enumerate(chunks,1):obj.SetUserAttribute(title,i,chunk,nx.Update.Option.Now)
    if read(obj,title)!=value:raise ValueError('Native thread record did not persist')

def face_id(face,nx=None):
    if present(face,FACE_ID):return face.GetStringUserAttribute(FACE_ID,-1)
    if nx is None:return None
    ident=uuid.uuid4().hex
    face.SetUserAttribute(FACE_ID,-1,ident,nx.Update.Option.Now)
    if face.GetStringUserAttribute(FACE_ID,-1)!=ident:raise ValueError('Thread face identity did not persist')
    return ident

def request_digest(row):
    return digest({k:v for k,v in row.items() if k!='face_tag'})
