"""Cold-start project pointer union. Never reads or copies project contents."""
import copy,json,os,time
from pathlib import Path

KEYS=('local-projects','project-order','app-server-project-id-by-legacy-project-id-by-host')

def without_duplicate_aliases(state, identity):
    result=copy.deepcopy(state)
    projects=result.get('local-projects') or {}
    mapping=(result.get(KEYS[2]) or {}).get(identity,{})
    # The desktop can re-import an app-server ID as a legacy project ID.
    # Collapse only confirmed aliases, and preserve entries with independent state.
    other_state=json.dumps({key:value for key,value in state.items() if key not in KEYS})
    removed=set()
    for legacy,canonical in list(mapping.items()):
        local=mapping.get(canonical)
        if legacy==canonical or not local or local==canonical:
            continue
        original=projects.get(legacy)
        duplicate=projects.get(canonical)
        if not original or canonical in other_state or local in other_state:
            continue
        if duplicate is None:
            removed.add(canonical)
            mapping[legacy]=local
            continue
        ignored={'id','createdAt','updatedAt'}
        if {k:v for k,v in original.items() if k not in ignored}!={k:v for k,v in duplicate.items() if k not in ignored}:
            continue
        del projects[canonical]
        removed.add(canonical)
        mapping[legacy]=local
    for ident in removed:
        mapping.pop(ident,None)
    if removed:
        result['project-order']=[i for i in result.get('project-order',[]) if i not in removed]
    return result

def merge_metadata(states,target,identity):
    clean=[]
    for state in states:
        for host in (state.get(KEYS[2]) or {}):
            if host.startswith('local:'):
                state=without_duplicate_aliases(state,host)
        clean.append(state)
    result=without_duplicate_aliases(target,identity);projects={};order=[];mapping={}
    for state in clean:
        for ident,row in (state.get('local-projects') or {}).items():
            if ident in projects and projects[ident].get('rootPaths')!=row.get('rootPaths'):
                raise ValueError('Conflicting project identities; resolve their roots before synchronizing')
            if ident not in projects or row.get('updatedAt',0)>projects[ident].get('updatedAt',0):
                projects[ident]=copy.deepcopy(row)
        for ident in state.get('project-order') or []:
            if ident not in order:order.append(ident)
        for host,ids in (state.get(KEYS[2]) or {}).items():
            if host.startswith('local:'):
                for legacy,server in ids.items():mapping.setdefault(legacy,server)
    for ident in projects:
        if ident not in order:order.append(ident)
    result['local-projects']=projects;result['project-order']=[i for i in order if i in projects]
    hosts=result.setdefault(KEYS[2],{})
    # Existing target mappings win; the broker returns canonical IDs for shared
    # catalog entries, and creates target project metadata on first thread/start.
    hosts[identity]={**mapping,**hosts.get(identity,{})}
    return result

def synchronize(settings,only_profiles=None):
    paths=[Path(p['home'])/'.codex-global-state.json' for p in settings.profiles.values()]
    raw=[p.read_bytes() if p.exists() else None for p in paths]
    states=[json.loads(x.decode('utf-8')) if x else {} for x in raw]
    planned=[merge_metadata(states,state,'local:'+profile['home']) for state,profile in zip(states,settings.profiles.values())]
    # Check every input again before changing any output. Running native hosts
    # may still have cached state; use during a controlled cold start only.
    if any((p.read_bytes() if p.exists() else None)!=old for p,old in zip(paths,raw)):
        raise ValueError('Native metadata changed during preparation; retry after the windows are idle')
    backup=settings.state_dir/'metadata-backups';backup.mkdir(parents=True,exist_ok=True)
    changes=[]
    for name,path,old,state,merged in zip(settings.profiles,paths,raw,states,planned):
        if only_profiles is not None and name not in only_profiles:continue
        if state==merged:continue
        checkpoint={key:{'present':key in state,'value':state.get(key)} for key in KEYS}
        saved=backup/(name+'-'+str(time.time_ns())+'.json')
        saved.write_text(json.dumps(checkpoint,ensure_ascii=False),encoding='utf-8')
        if (path.read_bytes() if path.exists() else None)!=old:raise ValueError('Native metadata changed; no overwrite performed')
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name(path.name+'.deskmate.tmp')
        temporary.write_text(json.dumps(merged,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
        os.replace(temporary,path);changes.append(name)
    return {'updatedProfiles':changes,'projectGroups':len(planned[0].get('local-projects',{})),'projectFilesCopied':0,'requiresWindowRestart':True}
