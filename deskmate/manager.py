"""Local account registry for the native multi-instance manager; no login secrets."""
import argparse,base64,json,os,sys,time,uuid
import asyncio
import subprocess
from pathlib import Path
from .config import Settings
from .worker import Worker
from .server import AUTH_OVERRIDES

class Registry:
    def __init__(self,config):self.path=Path(config).resolve()
    def _read(self):
        raw=self.path.read_bytes();value=json.loads(raw.decode('utf-8'))
        settings=Settings.from_dict(value)
        return raw,value,settings
    @staticmethod
    def _name(name):
        name=name.strip()
        if not name or len(name)>64 or any(ord(c)<32 for c in name):
            raise ValueError('账号名称须为 1–64 个可显示字符')
        return name
    def _labels_path(self,settings):return settings.state_dir/'manager-labels.json'
    def _labels(self,settings):
        path=self._labels_path(settings)
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    @staticmethod
    def _write(path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(temp,path)
    def list_profiles(self):
        _,_,settings=self._read();labels=self._labels(settings)
        return [{'id':name,'name':labels.get(name,('主账号 A' if name=='A' else '账号 '+name)),
                 'home':p['home'],'app':p.get('app',''),'electronData':p.get('electronData',''),
                 'loginConfigured':Path(p['home'],'auth.json').is_file()} for name,p in settings.profiles.items()]
    def add(self,name):
        name=self._name(name);raw,value,settings=self._read()
        number=0
        while True:
            ident=chr(65+number) if number<26 else 'Account'+str(number+1)
            if ident not in value['profiles']:break
            number+=1
        first=next(iter(settings.profiles.values()));base=self.path.parent
        value['profiles'][ident]={'home':str(base/'profiles'/(ident+'-'+uuid.uuid4().hex[:12])/'.codex'),
            'app':first.get('app',''),'electronData':str(base/'windows'/ident)}
        Settings.from_dict(value)
        profile_home = Path(value['profiles'][ident]['home'])
        profile_home.mkdir(parents=True, exist_ok=True)
        with (profile_home / 'config.toml').open('x', encoding='utf-8') as stream:
            stream.write('cli_auth_credentials_store = "file"\n')
        backup=base/'manager-backups';backup.mkdir(exist_ok=True)
        (backup/('config-'+str(time.time_ns())+'.json')).write_bytes(raw)
        if self.path.read_bytes()!=raw:raise ValueError('配置已变化，请刷新后再添加')
        self._write(self.path,value)
        labels=self._labels(settings);labels[ident]=name;self._write(self._labels_path(settings),labels)
        return next(row for row in self.list_profiles() if row['id']==ident)
    def rename(self,ident,name):
        name=self._name(name);_,_,settings=self._read()
        if ident not in settings.profiles:raise ValueError('没有这个账号配置')
        labels=self._labels(settings);labels[ident]=name;self._write(self._labels_path(settings),labels)
        return {'id':ident,'name':name}

def account_nickname(profile_home, account):
    name = account.get('name')
    if isinstance(name, str) and name.strip():
        return name.strip()
    email = account.get('email')
    if not isinstance(email, str) or not email:
        return None
    try:
        auth = json.loads((Path(profile_home) / 'auth.json').read_bytes())
        token = auth['tokens']['id_token']
        claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '==='))
        name = claims.get('name')
        if claims.get('email', '').casefold() == email.casefold() and isinstance(name, str):
            return name.strip() or None
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        pass
    return None


def profile_env(settings, profile):
    environment = {
        key: value for key, value in os.environ.items()
        if key.upper() not in AUTH_OVERRIDES and not key.upper().startswith('DESKMATE_')
    }
    environment['CODEX_HOME'] = settings.profiles[profile]['home']
    return environment


def logout(settings, profile):
    if profile not in settings.profiles:
        raise ValueError('账号配置不存在')
    env = profile_env(settings, profile)
    if not Path(env['CODEX_HOME']).is_dir():
        raise ValueError('账号目录不存在')
    def run(*args):
        return subprocess.run([settings.codex, *args], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=15)
    try:
        if run('logout').returncode:
            raise ValueError('Codex 未能退出登录')
        result = run('login', 'status')
    except subprocess.TimeoutExpired as exc:
        raise ValueError('操作超时，请刷新登录状态') from exc
    if result.returncode != 1 or b'Not logged in' not in (result.stdout + result.stderr).splitlines():
        raise ValueError('尚未确认退出，请检查 Codex 登录状态')
    return True


async def check_bounded(settings, profiles):
    limit = asyncio.Semaphore(4)
    async def check(name):
        async with limit:
            return await check_login(settings, name)
    return await asyncio.gather(*(check(n) for n in profiles), return_exceptions=True)


async def check_login(settings, profile):
    environment = profile_env(settings, profile)
    if not Path(environment['CODEX_HOME']).is_dir():
        return {'status': '待登录'}
    worker = Worker(profile, [settings.codex, 'app-server'], env=environment,
                    on_event=lambda _: None, on_request=lambda _: None,
                    on_disconnect=lambda: None, timeout=15)
    try:
        await worker.start({'clientInfo': {'name': 'deskmate-login-check', 'version': '1'}})
        account = (await worker.call('account/read', {'refreshToken': False})).get('account') or {}
        if account.get('type') != 'chatgpt':
            return {'status': '待登录'}
        identity = {'email': account.get('email') or '',
                    'nickname': account_nickname(environment['CODEX_HOME'], account)}
        try:
            limits = await worker.call('account/rateLimits/read', {})
        except Exception as error:
            if any(marker in str(error).lower() for marker in ('401', 'unauthorized', 'refresh token', 'token expired')):
                return {'status': '需重新登录', **identity}
            return {'status': '暂无法核验', **identity}
        if not limits.get('accountId') or not identity['email']:
            return {'status': '暂无法核验', **identity}
        return {'status': '额度用完' if limits.get('ordinaryUsageAllowed') is False else '登录已验证',
                'accountId': limits.get('accountId'), **identity}
    finally:
        await worker.close()

def login_summary(profiles, rows, display_names=False):
    result={}
    for name,row in zip(profiles,rows):
        if isinstance(row,Exception):
            result[name]='暂无法核验'
        elif any(isinstance(other,dict) and other is not row and any(
            row.get(key) and str(row[key]).casefold()==str(other.get(key)).casefold() for key in ('accountId','email')
        ) for other in rows):
            result[name]='重复登录'
        else:
            result[name]=row['status']
        if display_names:
            result[name]={'status':result[name], **{
                key: row.get(key) if isinstance(row,dict) else None for key in ('email','nickname')
            }}
    return result


def validate_launch(statuses, requested, login_only=False):
    if not requested or any(key not in statuses for key in requested):
        raise ValueError('请选择有效的账号。')
    if login_only:
        if len(requested) != 1:
            raise ValueError('切换登录时请只选一个账号。')
        return
    for key in requested:
        status = statuses[key]
        if status != '登录已验证':
            raise ValueError(f'账号 {key} · {status}。请右键该行切换登录，再刷新状态。')


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['list','add','rename','check-login','guard','logout'])
    p.add_argument('--config',required=True);p.add_argument('--name');p.add_argument('--profile')
    p.add_argument('--display-names', action='store_true')
    p.add_argument('--login-only',action='store_true')
    args=p.parse_args()
    try:
        r=Registry(args.config)
        if args.command=='list':value=r.list_profiles()
        elif args.command=='add':value=r.add(args.name or '')
        elif args.command=='rename':value=r.rename(args.profile,args.name or '')
        elif args.command=='logout':value=logout(Settings.load(args.config),args.profile)
        else:
            settings=Settings.load(args.config)
            deleted=r.path.parent/'manager-removed.json'
            removed=set(json.loads(deleted.read_text(encoding='utf-8-sig'))) if deleted.exists() else set()
            profiles=[name for name in settings.profiles if name not in removed]
            async def check_all():
                rows=await check_bounded(settings, profiles)
                return login_summary(profiles, rows, args.display_names)
            if args.command=='guard':
                requested=(args.profile or '').split(',')
                statuses = dict.fromkeys(profiles) if args.login_only else asyncio.run(check_all())
                validate_launch(statuses, requested, args.login_only)
                value=True
            else:
                value=asyncio.run(check_all())
        print(json.dumps(value,ensure_ascii=False));return 0
    except (ValueError,OSError,KeyError) as error:
        print(str(error),file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
