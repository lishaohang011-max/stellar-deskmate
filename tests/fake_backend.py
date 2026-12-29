"""Small JSON-RPC subprocess used by transport tests; never contacts a model."""
import json
import os
import sys

for line in sys.stdin:
    req=json.loads(line)
    if req.get('method')=='initialized':continue
    if req.get('method')=='initialize':
        result={'userAgent':'fake-test-only'}
    elif req.get('method')=='reverse':
        print(json.dumps({'id':19,'method':'item/commandExecution/requestApproval','params':{'threadId':'fake'}}),flush=True)
        answer=json.loads(sys.stdin.readline())
        result={'decision':answer.get('result')}
    elif req.get('method')=='crash':
        sys.exit(0)
    elif req.get('method')=='notify':
        print(json.dumps({'method':'thread/status/changed','params':{'threadId':'fake','status':{'type':'idle'}}}),flush=True)
        result={}
    elif req.get('method')=='account/read':
        result={'account':{'home':os.environ.get('CODEX_HOME')}}
    elif req.get('method') in ('thread/list','thread/search','project/list'):
        result={'data':[],'nextCursor':None}
    elif req.get('method')=='thread/read':
        result={'thread':{'id':req['params']['threadId'],'cwd':os.getcwd(),'model':'fake-model',
                         'modelProvider':'openai','historyMode':'paginated','status':{'type':'notLoaded'},'turns':[]}}
    elif req.get('method') in ('thread/loaded/list','thread/turns/list'):
        result={'data':[],'nextCursor':None}
    else:result=req.get('params',{})
    if 'id' in req: print(json.dumps({'id':req['id'],'result':result}),flush=True)
