"""Private, bounded compatibility snapshot for self-contained local rollouts.

Paginated fork in another CODEX_HOME cannot resolve the original state DB.
Legacy path-fork can read a self-contained rollout. Never relabel history that
references inherited ranges or compressed storage: that would lose context.
"""
import copy,hashlib,json,os
from pathlib import Path

class HistoryExporter:
    @staticmethod
    def canonical(path):
        value=str(Path(path).resolve())
        if os.name=='nt':
            if value.startswith('\\\\?\\UNC\\'):value='\\\\'+value[8:]
            elif value.startswith('\\\\?\\'):value=value[4:]
        return Path(os.path.normcase(value))

    def __init__(self,roots,destination,max_bytes=50*1024*1024):
        self.roots=[self.canonical(p) for p in roots];self.destination=Path(destination)
        self.max_bytes=max_bytes

    def snapshot(self,thread):
        path=Path(thread['path']).resolve()
        if not any(self.canonical(path).is_relative_to(root) for root in self.roots):
            raise ValueError('History path is outside configured account homes')
        before=path.stat()
        if before.st_size>self.max_bytes:raise ValueError('History exceeds safe export size; no partial context will be sent')
        raw=path.read_bytes()
        if len(raw)>self.max_bytes:raise ValueError('History grew during export')
        rows=[json.loads(line) for line in raw.decode('utf-8').splitlines() if line.strip()]
        if not rows or rows[0].get('type')!='session_meta':raise ValueError('Missing history metadata')
        meta=rows[0].get('payload',{})
        if meta.get('id')!=thread['id']:raise ValueError('History belongs to another task')
        if meta.get('history_base'):raise ValueError('History has inherited ranges; a complete lineage exporter is required')
        allowed={'session_meta','response_item','event_msg','turn_context','compacted','world_state','token_usage_record',
                 'inter_agent_communication_metadata'}
        if any(r.get('type') not in allowed for r in rows):raise ValueError('History contains unsupported/compressed records; export refused')
        after=path.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('History changed during export; stop the original task first')
        # Preserve original creator identity and all content. Only adapt storage
        # contract in the private copy; native fork supplies the target identity.
        rows[0]=copy.deepcopy(rows[0]);rows[0]['payload']['history_mode']='legacy'
        payload=('\n'.join(json.dumps(r,ensure_ascii=False,separators=(',',':')) for r in rows)+'\n').encode('utf-8')
        digest=hashlib.sha256(payload).hexdigest()
        self.destination.mkdir(parents=True,exist_ok=True)
        target=self.destination/(digest+'.jsonl')
        if not target.exists():
            temporary=target.with_suffix('.tmp')
            fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(payload)
            os.replace(temporary,target)
        return str(target.resolve())
