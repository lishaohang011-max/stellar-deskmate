"""Diagnostics and foreground service entry points; never sign users in implicitly."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .config import Settings
from .hub import Hub
from .native_status import NativeObserver
from .server import Service
from .worker import Worker


async def wait_until_idle(service, grace=120, interval=5):
    """Only retire an unattended broker with no known in-flight work."""
    clock = asyncio.get_running_loop().time
    since = clock()
    while True:
        await asyncio.sleep(interval)
        if (service.peers or any(w.pending for w in service.workers.values())
                or any(s and s.get('type') == 'active' for s in service.hub.statuses.values())):
            since = clock()
        elif clock() - since >= grace:
            return


async def broker(settings):
    service=Service(settings)
    await service.start()
    if settings.native_status:
        observer=NativeObserver(service.hub)
        if await observer.start():service.observer=observer
    print(json.dumps({'ready':True,'port':service.port,'profiles':list(settings.profiles)}),flush=True)
    try:await wait_until_idle(service)
    finally:await service.close()


async def probe(settings, *, login_only=False):
    workers={}; identities={}
    async def no_request(message):
        raise RuntimeError('A read-only compatibility probe does not approve server requests')
    try:
        for name,profile in settings.profiles.items():
            env=dict(os.environ,CODEX_HOME=profile['home'])
            for key in ('CODEX_CLI_PATH','CODEX_ACCESS_TOKEN','CODEX_API_KEY','OPENAI_API_KEY'):
                env.pop(key,None)
            worker=Worker(name,[settings.codex,'app-server'],env=env,
                on_event=lambda m:None,on_request=no_request,on_disconnect=lambda:None,
                timeout=settings.request_timeout)
            workers[name]=worker
            await worker.start({'clientInfo':{'name':'codex-deskmate-probe','title':'Codex Deskmate read-only probe','version':'0.1.0'},'capabilities':{'experimentalApi':True}})
            try:
                result=await worker.call('account/read',{'refreshToken':login_only})
            except Exception:
                if not login_only:
                    raise
                result={}
            account=result.get('account') or {}
            identity=account.get('email') or account.get('chatgptAccountId') or account.get('id')
            identities[name]=identity.casefold() if identity else None
        if login_only:
            print(json.dumps({
                name: 'duplicate' if identity and list(identities.values()).count(identity)>1
                else 'signedIn' if identity else 'signInRequired'
                for name,identity in identities.items()
            }))
            return 0
        hub=Hub(workers);hub.attach('probe',next(iter(workers)),lambda m:None)
        projects=await hub.request('probe','project/list',{'limit':100})
        threads=await hub.request('probe','thread/list',{'limit':100,'useStateDbOnly':True})
        complete_identity=all(identities.values())
        report={'profiles':{name:{'signedIn':bool(value),'identityHash':hashlib.sha256(value.encode()).hexdigest()[:12] if value else None} for name,value in identities.items()},
                'differentAccounts':complete_identity and len(set(identities.values()))==len(identities),
                'sharedProjectPage':len(projects['data']),'sharedThreadPage':len(threads['data']),
                'hasMoreThreads':bool(threads['nextCursor']),
                'modelRequests':0,'nativeGuiVerified':False}
        print(json.dumps(report,indent=2))
        return 0 if report['differentAccounts'] else 1
    finally:
        await asyncio.gather(*(w.close() for w in workers.values()),return_exceptions=True)


def main():
    parser=argparse.ArgumentParser(description='Experimental native Codex multi-profile mirror adapter')
    parser.add_argument('command',choices=['broker','doctor','probe','sync-metadata','login-check'])
    parser.add_argument('--config',required=True)
    parser.add_argument('--profiles',help='Comma-separated target profiles for metadata preparation')
    args=parser.parse_args()
    try:
        settings=Settings.load(args.config)
        if args.command=='sync-metadata':
            from .project_metadata import synchronize
            selected=set(args.profiles.split(',')) if args.profiles else None
            if selected is not None and not selected.issubset(settings.profiles):raise ValueError('Unknown metadata target profile')
            print(json.dumps(synchronize(settings,selected),indent=2));return 0
        if args.command=='broker':asyncio.run(broker(settings));return 0
        if args.command=='probe':return asyncio.run(probe(settings))
        if args.command=='login-check':return asyncio.run(probe(settings,login_only=True))
        version=subprocess.run([settings.codex,'--version'],capture_output=True,text=True,timeout=10,check=True).stdout.strip()
        print(json.dumps({'codexVersion':version,'windows':os.name=='nt','nodeAvailable':shutil.which('node') is not None,
            'profileHomesExist':{n:Path(p['home']).is_dir() for n,p in settings.profiles.items()},
            'authFilesPresent':{n:Path(p['home'],'auth.json').is_file() for n,p in settings.profiles.items()},
            'nativeGuiVerified':False},indent=2))
        return 0
    except KeyboardInterrupt:return 130
    except Exception as error:
        # No environment dumps, request bodies or credential contents.
        sys.stderr.write(f'Deskmate: {type(error).__name__}: {error}\n');return 1


if __name__=='__main__':raise SystemExit(main())
