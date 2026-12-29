"""Non-secret local configuration. Login files always stay in their native homes."""
from dataclasses import dataclass,replace
import json
import os
from pathlib import Path
import re


@dataclass(frozen=True)
class Settings:
    codex: str
    state_dir: Path
    profiles: dict
    host: str='127.0.0.1'
    port: int=0
    request_timeout: float=60
    native_status: bool=True
    source_path: Path | None=None

    @classmethod
    def from_dict(cls,value):
        allowed={'version','codex','stateDir','profiles','host','port','requestTimeout','nativeStatus'}
        if not isinstance(value,dict) or set(value)-allowed:
            raise ValueError('Unsupported configuration field; credentials must not be stored here')
        if value.get('version',1)!=1:raise ValueError('Unsupported config version')
        if value.get('host','127.0.0.1')!='127.0.0.1':raise ValueError('Only loopback listening is supported')
        profiles=value.get('profiles')
        if not isinstance(profiles,dict) or len(profiles)<2:
            raise ValueError('Configure at least two independent profiles')
        resolved={};homes=set();windows=set()
        for name,profile in profiles.items():
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}',name):raise ValueError('Use a short alphanumeric profile name')
            if not isinstance(profile,dict) or set(profile)-{'home','electronData','app'}:
                raise ValueError('Unsupported profile field')
            home=Path(profile['home']).expanduser().resolve()
            key=os.path.normcase(str(home))
            if key in homes:raise ValueError('Profiles must have distinct authentication homes')
            if profile.get('electronData'):
                data = os.path.normcase(str(Path(profile['electronData']).expanduser().resolve()))
                if data in windows:
                    raise ValueError('Each profile needs a distinct electronData directory')
                windows.add(data)
            homes.add(key);resolved[name]={**profile,'home':str(home)}
        timeout=value.get('requestTimeout',60)
        if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not 1<=timeout<=300:
            raise ValueError('Request timeout must be between 1 and 300 seconds')
        port=value.get('port',0)
        if isinstance(port,bool) or not isinstance(port,int) or not 0<=port<=65535:raise ValueError('Invalid port')
        codex=Path(value['codex']).expanduser().resolve()
        if not codex.is_file():raise ValueError('The native Codex executable does not exist')
        return cls(str(codex),Path(value['stateDir']).expanduser().resolve(),resolved,
                   port=port,request_timeout=timeout,native_status=bool(value.get('nativeStatus',True)))

    @classmethod
    def load(cls,path):
        return replace(cls.from_dict(json.loads(Path(path).read_text(encoding='utf-8'))),source_path=Path(path).resolve())
