'use strict';
const bridge=window.chrome?.webview, send=(cmd,opts={})=>bridge?.postMessage({cmd,...opts});
let rows=[],chosen=new Set(),showRemoved=false,editing='',pending=null,taskRows=[],taskChoice=new Set(),seq=0,lastState={},timeout;
const text=(id,v)=>el(id).textContent=v;
const pad=n=>String(n).padStart(2,'0');
const platform=r=>r.provider||(r.buddy?'WorkBuddy':'Codex');
const tag=r=>'#'+String(r.n).padStart(3,'0')

const list=el('members')
let start=0,subset=[],catalog=[],found=[],provider='',scanning=false
function numberRows(items){
 const ids=JSON.parse(localStorage.accountNumbers||'[]')
 for(const r of items){
  if(!ids.includes(r.id))ids.push(r.id)
  r.n=ids.indexOf(r.id)+1
 }
 localStorage.accountNumbers=JSON.stringify(ids)
 return items
}

const click=(id,fn)=>el(id).onclick=fn;
function button(label,fn,cls='line'){const b=document.createElement('button');b.className=cls;b.textContent=label;b.onclick=fn;return b}
function add(parent,tag,txt,cls=''){const a=document.createElement(tag);a.className=cls;a.textContent=txt;parent.append(a);return a}
function popup(id){const d=el(id);if(!d.open)d.showModal()}
function back(){document.querySelectorAll('dialog[open]').forEach(d=>d.close())}
function ask(q,fn,title='操作确认',ok='确定'){
 pending=fn;text('question',q);el('ask').querySelector('h2').textContent=title;text('confirm',ok);popup('ask');el('cancel').focus()
}
click('cancel',()=>el('ask').close());click('confirm',()=>{el('ask').close();const fn=pending;pending=null;fn?.()})
function toast(msg){clearTimeout(timeout);text('toast',msg);el('toast').classList.add('on');timeout=setTimeout(()=>el('toast').classList.remove('on'),3200)}
for(const d of document.querySelectorAll('dialog')){
 d.querySelector('.close').onclick=()=>d.close();
 d.onclick=e=>{const r=d.getBoundingClientRect();if(e.target===d&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))d.close()}
 d.onclose=()=>{if(!document.querySelector('dialog[open]')){document.querySelector('nav .selected')?.classList.remove('selected');el('home').classList.add('selected')}}
}
function openPage(id){
 if(id==='team'){showRemoved=false;el('search').value='';renderTeam()}
 document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('selected',b.dataset.open===id||id==='settings'&&b.id==='home'));popup(id)
}
document.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>openPage(b.dataset.open))
document.addEventListener('click',e=>{const b=e.target.closest('button');if(b&&!b.disabled&&b.id!=='sound')beep(b.classList.contains('close')?420:600)},true)
click('home',()=>{if(el('motion').checked)document.querySelector('main').animate([{opacity:.35},{opacity:1}],350);send('refresh')})
click('full',()=>{if(bridge)send('full');else if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen()})
click('verifyProjects',()=>{el('sidebarReport').close();send('verifyProjects')})
click('syncProjects',()=>ask('合并所有未删除的 Codex 配置中的本地项目目录。以右侧 B 的名称和排列为准，保留其他配置独有的项目。共同项目的聊天从来源读取。登录和额度各自独立。',()=>{back();send('syncProjects')},'同步左侧项目','同步'))
click('classic',()=>{back();send('classic')})
el('audio').checked=localStorage.sound==='on';el('motion').checked=localStorage.motion!=='off'&&!matchMedia('(prefers-reduced-motion:reduce)').matches
document.body.classList.toggle('still',!el('motion').checked)
updateSound(false)
el('audio').addEventListener('change',()=>localStorage.sound=el('audio').checked?'on':'off')
el('sound').addEventListener('click',()=>localStorage.sound=el('audio').checked?'on':'off')
el('motion').addEventListener('change',()=>localStorage.motion=el('motion').checked?'on':'off')
function tick(){if(state==='idle'&&!document.hidden)text('timer',new Date().toTimeString().slice(0,5))}
tick();setInterval(tick,10000)
function warning(r){return ['同一账号','需重新登录'].includes(r.login)}
function avatar(r){
 const wrap=document.createElement('span');wrap.className='helmet'
 const face=add(wrap,'i','','portrait')
 face.style.backgroundPosition=[0,50,100][(r.n-1)%3]+'% 50%'
 face.style.filter='hue-rotate('+([0,0,0,180,131,-45,40,-36,82,300][r.n-1]??r.n*137.508%360)+'deg) saturate(1.24)'
 wrap.style.setProperty('--tone','hsl('+(r.n*137.508+300)%360+' 78% 69%)')
 return wrap
}
function card(r){
 const box=document.createElement('article');box.className='glass station';box.dataset.id=r.id
 const pick=button('',()=>{
  if(chosen.has(r.id))chosen.delete(r.id);else chosen.add(r.id)
  updateSelection()
 },'pick')
 pick.setAttribute('aria-label','选择 '+platform(r)+' '+r.id+' '+r.name)
 const top=add(pick,'span','','topline')
 top.append(avatar(r))
 add(top,'span',platform(r),'platform')
 add(top,'small',tag(r),'serial')
 add(top,'i','✓','box')
 const name=add(pick,'strong',r.name,'title');name.title=r.name
 if(r.identity&&r.identity!==r.name)add(name,'small',r.identity,'identityHint')
 const status=add(pick,'span','','status')
 const windowRow=add(status,'span','','metric')
 add(windowRow,'small','窗口');add(windowRow,'span',r.state,r.pid?'lit':'')
 const loginRow=add(status,'span','','metric')
 add(loginRow,'small','登录');add(loginRow,'span',r.login,warning(r)?'alert':'')
 const actions=add(box,'div','','cardActions')
 const open=button(r.starting?'正在启动…':r.open?'显示窗口':r.pid?'恢复原窗口':'启动窗口',()=>launch([r.id]),'openOne')
 add(open,'span','↗')
 open.disabled=!!lastState.busy||r.starting
 const more=button('•••',()=>details(r),'more');more.title='管理此账号';more.setAttribute('aria-label','管理 '+r.name)
 actions.append(open,more);box.prepend(pick)
 box.oncontextmenu=e=>{e.preventDefault();details(r)}
 return box
}
function matches(r,val){return [tag(r),platform(r),r.name].join(' ').toLowerCase().includes(val.trim().toLowerCase())}
function canAdd(){return el('workFilter').value==='all'&&!el('find').value.trim()}
function rowCount(){return Math.ceil((subset.length+Number(canAdd()))/4)}
function filterRows(){
 subset=rows.filter(r=>!r.removed&&matches(r,el('find').value)&&({all:true,active:r.open||r.pid,off:!r.open&&!r.pid,picked:chosen.has(r.id)})[el('workFilter').value])
}
function render(){
 if(state==='count')return
 const visible=rows.filter(r=>!r.removed)
 chosen=new Set([...chosen].filter(id=>visible.some(r=>r.id===id)))
 const focus=document.activeElement,prevId=focus.closest('.station')?.dataset.id
 
 filterRows();const pages=rowCount()
 start=Math.max(0,Math.min(start,pages-1))
 const current=subset.slice(start*4,start*4+4)
 list.replaceChildren(...current.map(card))
 if(!visible.length){
  const empty=button('',()=>providers(),'glass empty')
  add(empty,'strong','还没有账号');add(empty,'span','＋ 添加第一个账号');list.append(empty)
 }else if(!subset.length)list.append(button('没有匹配的账号　·　清除筛选',clearFilter,'glass empty'))
 else if(current.length<4&&canAdd()){
  const tile=button('',providers,'glass station vacant')
  add(tile,'span','＋');add(tile,'strong','添加预设');list.append(tile)
 }
 text('range',current.length?'显示 '+pad(start*4+1)+' – '+pad(start*4+current.length)+'　/　共 '+subset.length+' 个账号':'共 '+subset.length+' 个账号')
 el('jump').replaceChildren(...Array.from({length:pages},(_,i)=>new Option(pad(i+1),i)))
 el('jump').value=start;el('pages').hidden=pages<=1
 text('total','/ '+pad(pages)+' 行');el('prev').disabled=start===0;el('next').disabled=start>=pages-1
 if(prevId)Array.from(list.children).find(c=>c.dataset.id===prevId)?.querySelector(focus.matches('.pick')?'.pick':focus.matches('.more')?'.more':'.openOne')?.focus({preventScroll:true})
 if(el('team').open)renderTeam()
 if(el('account').open){
  const detail=visible.find(r=>r.id===el('account').dataset.id)
  if(detail)refreshDetails(detail)
 }
 const warn=visible.some(warning)
 text('check',lastState.checking?'核验中…':warn?'需核对账号 ↻':'刷新状态 ↻')
 el('check').className=warn?'alert':'lime'
 text('phase',lastState.busy?'正在处理…':'账号工作台');text('hint',lastState.busy?'PROCESSING':'WORKSPACE')
 text('running',pad(rows.filter(r=>r.pid||r.open).length)+' 个运行中 ↗')
 updateSelection()
}
function updateSelection(){
 if(el('workFilter').value==='picked'&&subset.length!==chosen.size&&subset.some(r=>!chosen.has(r.id)))return render()
 for(const box of list.querySelectorAll('[data-id]')){
  const yes=chosen.has(box.dataset.id);box.classList.toggle('picked',yes);box.querySelector('.pick').setAttribute('aria-pressed',yes)
 }
 const current=subset.slice(start*4,start*4+4)
 const canClear=current.length&&current.every(r=>chosen.has(r.id))
 text('rowPick',canClear?'取消本行':'全选本行')
 el('rowPick').disabled=!current.length
 text('chosen',pad(chosen.size)+' / '+pad(rows.filter(r=>!r.removed).length))
 
 const selected=rows.filter(r=>chosen.has(r.id))
 el('shutdown').disabled=!!lastState.busy||!selected.some(r=>!r.cli&&!r.plain&&(r.open||r.pid))
 el('launch').disabled=!!lastState.busy||!chosen.size
 el('launch').querySelector('strong').textContent=selected.length&&selected.every(r=>r.open)?'显示所选':'启动所选'
 el('launch').querySelector('small').textContent=selected.length&&selected.every(r=>r.open)?'SHOW WINDOWS':'LAUNCH'
}
function clearFilter(){el('workFilter').value='all';el('find').value='';start=0;render()}
function go(i){
 if(i===start||i<0||i>=rowCount())return
 const sign=Math.sign(i-start);start=i;render()
 if(el('motion').checked)list.animate([{transform:'translateY('+sign*14+'px)',opacity:.5},{transform:'none',opacity:1}],{duration:190,easing:'ease-out'})
}
el('find').oninput=el('workFilter').onchange=()=>{start=0;render()}
click('prev',()=>go(start-1));click('next',()=>go(start+1));el('jump').onchange=()=>go(Number(el('jump').value))
let wheel=0,last=0,swipe=0,prevTime=0
list.addEventListener('wheel',e=>{
 if(e.ctrlKey||e.shiftKey)return
 e.preventDefault();const now=performance.now();if(now-last<165)return;if(now-prevTime>450)wheel=0;prevTime=now
 wheel+=e.deltaY*(e.deltaMode?24:1)
 if(Math.abs(wheel)>=45){go(start+Math.sign(wheel));wheel=0;last=now}
},{passive:false})
list.addEventListener('touchstart',e=>swipe=e.touches[0].clientY,{passive:true})
list.addEventListener('touchend',e=>{const dy=swipe-e.changedTouches[0].clientY;if(Math.abs(dy)>40)go(start+Math.sign(dy))})
document.addEventListener('keydown',e=>{
 if(document.querySelector('dialog[open]')||e.target.matches('input,select'))return
 const next={ArrowUp:start-1,ArrowDown:start+1,PageUp:start-1,PageDown:start+1,Home:0,End:rowCount()-1}[e.key]
 if(next!==undefined){e.preventDefault();go(next)}
})
function renderTeam(){
 const found=rows.filter(r=>!!r.removed===showRemoved&&matches(r,el('search').value))
 el('all').replaceChildren(...found.map(r=>{
  const b=button('',()=>details(r),'member');b.append(avatar(r))
  const block=add(b,'div','');const line=add(block,'div','','nameLine');add(line,'small',tag(r));add(line,'b',r.name)
  add(block,'small',platform(r)+' · '+(r.identity&&r.identity!==r.name?r.identity+' · ':'')+r.state+' · '+r.login)
  const choose=button(chosen.has(r.id)?'✓':'＋',()=>{},'toggle')
  choose.setAttribute('aria-label','选择 '+r.name);choose.setAttribute('aria-pressed',chosen.has(r.id))
  choose.onclick=e=>{e.stopPropagation();chosen.has(r.id)?chosen.delete(r.id):chosen.add(r.id);render()}
  const shell=document.createElement('div');shell.className='accountRow';b.title=showRemoved?'恢复账号':'管理 '+r.name;const manage=button(showRemoved?'恢复':'•••',()=>details(r),'manage');manage.setAttribute('aria-label',b.title);shell.append(b,manage);if(!showRemoved)shell.append(choose);return shell
 }))
 if(!found.length)add(el('all'),'p',rows.length?'暂无匹配项':'添加账号后即可在这里管理。')
 text('removed',showRemoved?'返回账号列表':'已删除账号  /  '+pad(rows.filter(r=>r.removed).length))
 text('matched',found.length+' 个账号　 ·　 已选 '+chosen.size+' 个')
}
click('rowPick',()=>{const current=subset.slice(start*4,start*4+4);const clear=current.every(r=>chosen.has(r.id));current.forEach(r=>clear?chosen.delete(r.id):chosen.add(r.id));render()})
el('search').oninput=renderTeam;click('removed',()=>{showRemoved=!showRemoved;el('search').value='';renderTeam()})

function paintCatalog(){
 text('scanResult',scanning?'正在检查本机应用…':found===null?'未能识别，可手动选择平台。':found.length?'本机发现 '+found.join('、')+'。应用名称不代表已登录。':'未发现本机应用，可直接选择平台。')
 el('catalog').replaceChildren(...['Codex','WorkBuddy',...catalog].map(name=>{
  const detected=found?.includes(name)
  const b=button(name,()=>{
   el('providers').close()
   if(name==='WorkBuddy'){showRemoved=false;el('search').value=name;renderTeam();popup('team');return}
   edit(null,name)
  },detected?'detected':'')
  add(b,'small',(detected?'已发现 · ':'')+(name==='Codex'?'新建配置':name==='WorkBuddy'?'管理已有实例':name==='Claude Code'?'本机终端':'独立网页'))
  return b
 }))
}
function providers(){if(!scanning){scanning=true;send('discover')}paintCatalog();popup('providers')}
click('quickAdd',providers)
click('scan',providers)
function edit(r,source='Codex'){
 editing=r?.id||'';provider=source;el('value').value=r?.label||source+' '+pad(1+rows.filter(x=>platform(x)===source).length)
 el('editor').querySelector('button').textContent=r?'保存':'创建并打开'
 el('edit').querySelector('h2').textContent=r?'自定义命名':'添加 '+source+' 账号'
 popup('edit');el('value').focus();el('value').select()
}
click('add',providers)
el('editor').onsubmit=e=>{
 e.preventDefault();const name=el('value').value.trim();if(!name)return
 send(editing?'rename':provider==='Codex'?'add':'addWeb',{id:editing,name,source:provider})
 if(!editing){showRemoved=false;el('search').value=''}
 el('edit').close();el('account').close()
}
function refreshDetails(r){
 el('account').dataset.id=r.id
 text('identity',r.name+(r.email?'\n'+r.email:'')+'\n'+r.state+'  ·  '+r.login+(r.lastName?'\n上次使用 · '+r.lastName:'')+(r.login==='共用额度'?'\n其他窗口也使用此账号。可在本窗口内换号，恒星会自动更新。':warning(r)?'\n当前身份需要核对。请切换到不同账号后刷新。':''))
}
function details(r){
 if(!r){providers();return}
 if(r.removed){ask('将 '+r.name+' 放回工作台？',()=>send('restore',{id:r.id}),'恢复账号','恢复');return}
 el('account').querySelector('h2').textContent=platform(r)+'  /  '+tag(r)
 refreshDetails(r)
 const ops=el('ops');ops.replaceChildren()
 const op=(title,fn)=>{const a=button(title,fn);add(a,'span','↗');ops.append(a)}
 if(!r.starting)op(r.buddy&&r.pid?'恢复并最大化':r.open?'显示窗口':r.pid?'恢复原窗口':'启动窗口',()=>launch([r.id]))
 op('自定义命名',()=>edit(r))
 op('定位到工作台',()=>{back();clearFilter();go(Math.floor(subset.findIndex(x=>x.id===r.id)/4))})
 if(r.cli){
  op('查看安装说明',()=>send('browser',{id:r.id}))
 }else if(r.web){
  op('在系统浏览器打开',()=>ask('使用浏览器已有登录，与恒星的独立窗口分开。',()=>send('browser',{id:r.id}),'打开官网','继续'))
 }else if(r.buddy){
  if(r.pid)op('启动页卡住？重启此实例',()=>{back();send('restartBuddy',{id:r.id})})
  op('用其他 Windows 用户登录',()=>{back();send('windowsUser')})
  op('去 WorkBuddy 退出登录',()=>ask('打开对应实例后，在头像菜单中选择退出登录。完成后请回恒星刷新状态。',()=>launch([r.id]),'退出 WorkBuddy','打开客户端'))
 }else op('登录／切换账号',()=>{back();send('login',{id:r.id})})
 if(!r.buddy&&!r.cli&&!r.web){
  op('关闭窗口 · 保留登录信息',()=>{
   const current=rows.find(x=>x.id===r.id)
   if(!current?.pid){ask('这个窗口已关闭。恒星没有注销账号，下次打开时会沿用本机的有效登录。',()=>back(),'已保留登录信息','知道了');return}
   back()
   if(current.plain)send('closePlain',{id:current.id})
   else send('close',{ids:[current.id]})
  })
 }
 if(!r.buddy&&!r.cli)op('立即退出登录',()=>ask('确认退出 '+r.name+'（'+tag(r)+'）？'+(r.web?'将关闭这个独立窗口并清除其网站数据，未保存的草稿可能丢失。系统浏览器和其他设备不受影响。':'将执行 Codex logout，使用此配置的其他窗口也可能需要重新登录。请先保存工作。'),()=>{back();send('logout',{id:r.id})},'退出登录','确认退出'))
 if(r.open&&!r.web)op('收起窗口，保留任务',()=>{back();send('minimize',{id:r.id})})
 if((r.web&&!r.cli&&r.open)||(r.buddy&&r.pid&&!r.plain))op(r.web?'关闭此窗口':r.open?'退出客户端（保留登录）':'退出后台实例（保留登录）',()=>{back();send('close',{ids:[r.id]})})
 op('删除账号',()=>ask('从恒星移除「'+r.name+'」，可在已删除账号中恢复。保留本地登录和聊天，不会注销平台账号。需要清除登录时，请先退出。',()=>{el('account').close();send('remove',{id:r.id})},'删除账号','确认删除'))
 popup('account')
}

function launch(ids){
 if(ids.length>4){ask('每批最多启动 4 个窗口，请减少勾选后重试。',()=>{},'分批启动','知道了');return}
 if(!ids.length){toast('请先点击卡片选择要启动的账号');return}
 back();send('launch',{ids})
}
el('duration').value=localStorage.countdown||'0'
el('duration').onchange=()=>localStorage.countdown=el('duration').value
const launchIcon=el('launch').querySelector('svg').outerHTML
function cancelTimer(){
 clearInterval(interval);state='idle';el('launch').innerHTML=launchIcon+'<div><strong>启动所选</strong><small>LAUNCH</small></div>';tick();render()
}
document.addEventListener('visibilitychange',()=>{if(document.hidden&&state==='count')cancelTimer()})
document.addEventListener('click',e=>{if(state==='count'&&!e.target.closest('#launch'))cancelTimer()},true)
click('launch',()=>{
 if(state==='count'){cancelTimer();return}
 const ids=[...chosen],seconds=Number(el('duration').value)
 if(ids.length>4||!seconds||!ids.length||rows.some(r=>chosen.has(r.id)&&warning(r))||rows.filter(r=>chosen.has(r.id)).every(r=>r.open))return launch(ids)
 state='count';deadline=Date.now()+seconds*1000
 text('phase','准备启动');text('hint','LAUNCH SEQUENCE')
 el('launch').innerHTML='<div><strong>取消启动</strong><small>CANCEL</small></div>'
 let previous=seconds;text('timer','00:'+pad(seconds))
 interval=setInterval(()=>{
  const remaining=Math.ceil((deadline-Date.now())/1000)
  if(document.hidden||Date.now()-deadline>1500){cancelTimer();return}
  if(remaining<=0){cancelTimer();beep(960);launch(ids);return}
  if(remaining!==previous){previous=remaining;text('timer','00:'+pad(remaining));beep(480)}
 },100)
})
click('shutdown',()=>chosen.size?send('close',{ids:[...chosen]}):toast('请先点击卡片选择要关闭的实例'))
click('refresh',()=>{send('verify');toast('正在核验登录和窗口状态')})
function audit(){text('report','正在检查本机进程…');popup('audit');send('audit')}
click('process',audit);click('recheck',audit)
function listTasks(){
 const term=el('filter').value.toLowerCase()
 const items=taskRows.filter(t=>t.title.toLowerCase().includes(term))
 el('tasks').replaceChildren(...items.map(t=>{
 const b=button(t.title,()=>{if(taskChoice.has(t.id))taskChoice.delete(t.id);else if(taskChoice.size<12)taskChoice.add(t.id);else return text('note','最多选择 12 条')
 b.classList.toggle('active',taskChoice.has(t.id));el('save').disabled=true;seq++
 if(taskChoice.size){text('preview','正在读取…');send('preview',{source:el('source').value,ids:[...taskChoice],seq})}else text('preview','选择聊天以预览')
 text('note','已选 '+taskChoice.size+' 条')
 },taskChoice.has(t.id)?'active':'');b.title=t.title;return b}))
 if(!items.length)text('tasks','暂无匹配的聊天')
}
function loadTasks(){taskChoice.clear();taskRows=[];el('save').disabled=true;text('tasks','正在读取…');text('preview','选择聊天以预览');text('note','');el('filter').value='';send('tasks',{source:el('source').value,seq:++seq})}
el('source').onchange=loadTasks;el('filter').oninput=listTasks
click('activate',()=>{el('ticket').close();popup('library');text('note','正在检测来源…');send('sources',{seq:++seq})})
click('import',()=>send('import',{seq}));click('save',()=>send('save',{seq}))
el('library').addEventListener('close',()=>{seq++;taskRows=[];el('tasks').replaceChildren();text('preview','');el('save').disabled=true;send('clear')})
function receive(m){
 if(m.type==="activity"){activityEvent(m);return}
 if(m.seq!=null&&m.seq!==seq)return
 switch(m.type){
 case 'full':fullIcon(m.active);el('full').title=m.active?'退出全屏':'全屏';el('full').setAttribute('aria-label',el('full').title);break
 case 'created':back();clearFilter();go(Math.floor(subset.findIndex(r=>r.id===m.id)/4));break
 case 'found':scanning=false;found=m.items;paintCatalog();break
 case 'state':
  el('syncProjects').hidden=!m.sidebarSync;
  document.querySelector('[data-open="activity"]').hidden=!!m.independent;
  catalog=m.providers||[];rows=numberRows(m.rows);lastState=m;document.body.classList.toggle('running',m.busy);render();window.dispatchEvent(new Event('stellar-state'));break
 case 'sidebarReport':text('sidebarText',m.text);popup('sidebarReport');break
 case 'report':{
  const windows=rows.filter(r=>r.web&&!r.cli&&r.open).map(r=>tag(r)+'   /   '+platform(r)+'   /   '+r.name)
  text('report',windows.length?'独立网页窗口\n'+windows.join('\n')+'\n\n桌面客户端\n'+m.text:m.text);break
 }
 case 'error':if(scanning){scanning=false;found=null;paintCatalog()}ask(m.text,()=>{},'操作提示','知道了');break
 case 'notice':toast(m.text);break
 case 'sources':el('source').replaceChildren(...m.items.map(x=>new Option(x.label,x.id)));if(m.selected)el('source').value=m.selected;loadTasks();break
 case 'tasks':taskRows=m.items;listTasks();break
 case 'preview':text('preview',m.text);el('save').disabled=!m.text;break
 case 'saved':text('note','已导出 Markdown');break
 case 'failure':text('note','操作未完成');text('preview',m.text);if(!taskRows.length)text('tasks','请选择其他来源');break
 }
}
bridge?.addEventListener('message',e=>receive(e.data));send('ready')


document.addEventListener('keydown',e=>{if(e.key==='Escape'&&state==='count'){cancelTimer();return}if(e.key==='Escape'&&!document.querySelector('dialog[open]')&&el('full').title==='退出全屏')send('full')})
