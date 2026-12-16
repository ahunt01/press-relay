"""Small, loopback-only client for the local Meko MCP endpoint."""
from __future__ import annotations
import urllib.request, urllib.parse, json, os, itertools, uuid, time
from pathlib import Path

class DenyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise RuntimeError("Unexpected redirect from local engine")

class Meko:
    def __init__(self,*,credential=None):
        self.endpoint=os.environ.get('MEKO_LOCAL_URL','http://127.0.0.1:7777')
        target=urllib.parse.urlparse(self.endpoint)
        if (target.scheme!='http' or target.hostname!='127.0.0.1' or target.username is not None
            or target.password is not None or target.path or target.fragment or target.query or not target.port):
            raise ValueError("Use a loopback instance such as http://127.0.0.1:7777")
        self.__token=(credential if credential is not None else os.environ.pop('MEKO_LOCAL_TOKEN','')).strip()
        if not self.__token:
            raise RuntimeError('Start a fresh, unlinked local Meko and supply MEKO_LOCAL_TOKEN')
        self.open=urllib.request.build_opener(urllib.request.ProxyHandler({}),DenyRedirect()).open
        self.seq=itertools.count(1)
        self.timings=[]
        self.rpc('initialize',{'protocolVersion':'2025-06-18','capabilities':{},
                  'clientInfo':{'name':'press-relay','version':'1.0.0'}})
        self.rpc('notifications/initialized',{},notice=True)
        bootstrap=self.call('conversation_create',agent_id='press-setup',title='Create a fresh rehearsal pack',session_id=uuid.uuid4().hex)
        r=self.call('datapack_create',name='Press Relay '+uuid.uuid4().hex[:10],conversation_id=bootstrap['id'])
        self.datapack=r.get('datapack_id') or r.get('id') or r.get('datapack',{}).get('id')
        assert self.datapack, list(r)

    def rpc(self,method,params,notice=False):
        message={'method':method,'params':params,'jsonrpc':'2.0'}
        if not notice:message['id']=next(self.seq)
        request=urllib.request.Request(self.endpoint+'/mcp',data=json.dumps(message).encode(),headers={
            'Content-Type':'application/json','Accept':'application/json, text/event-stream',
            'Authorization':'Bearer '+self.__token})
        with self.open(request,timeout=60) as r:
            if notice:
                r.read()
                return
            res=json.load(r)
        if res.get('id')!=message['id'] or 'error' in res:
            raise RuntimeError('MCP request failed: '+method+' '+str(res.get('error',{}).get('code')))
        return res['result']

    def call(self,name,/,**args):
        if hasattr(self,'datapack'):
            args['datapack_id']=self.datapack
        begin=time.perf_counter()
        q=self.rpc('tools/call',{'name':name,'arguments':args})
        ms=(time.perf_counter()-begin)*1000
        self.timings.append({'tool':name,'ms':round(ms,3)})
        if q.get('isError'):
            detail=q.get('content',[{}])[0].get('text','')
            raise RuntimeError('Meko '+name+' failed. '+detail.replace(self.__token,'[redacted]')[:230])
        data=json.loads(q['content'][0]['text'])
        if 'error' in data:
            raise RuntimeError(name+': '+str(data['error'])+' '+str(data.get('detail','')).replace(self.__token,'[redacted]')[:165])
        if isinstance(data,dict) and 'data' in data and isinstance(data['data'],dict):
            data=data['data']
        return data

    def session(self,agent,ticket):
        r=self.call('conversation_create',agent_id=agent,title='Label import '+ticket,session_id=ticket)
        return {'agent_id':agent,'conversation_id':r['id']}

    def publish_guide(self,session,document):
        r=self.call('knowledgebase_upload_file',**session,path=str(Path(document).resolve()))
        for _ in range(320):
            if str(r.get('state','')).lower() in ('failed','error','rejected') or _ in (18,120):
                print('Index:',{k:str(r.get(k))[:205] for k in ('state','message','document_status','chunks_processed')},flush=True)
                if str(r.get('state','')).lower() in ('failed','error','rejected'):break
            if r.get('state')=='completed' and int(r.get('chunks_processed') or 0)>0:return r
            if 'key' not in r and 'document_key' not in r:break
            time.sleep(.25)
            r=self.call('knowledgebase_document_status',**session,document_key=r.get('key') or r['document_key'])
        return r
