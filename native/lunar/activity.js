'use strict'
const hub={items:[],item:null,view:null,index:0,watch:0,job:0,running:false,timer:0,revision:'',count:60}
const codexRows=()=>rows.filter(r=>!r.removed&&!r.web&&!r.buddy)
const accountTitle=id=>codexRows().find(r=>r.id===id)?.name||id
const taskKey=r=>JSON.stringify([r.source,r.id])
const folderLabel=path=>path.split(/[\\/]/).filter(Boolean).pop()||'未指定目录'
function targetOptions(){
 const choice=el('hubTarget'),before=choice.value
 const opts=codexRows().filter(r=>r.id!==hub.item?.source).map(r=>new Option(r.id+' · '+r.name+' / '+r.login,r.id))
 choice.replaceChildren(...opts)
 if(opts.some(o=>o.value===before))choice.value=before
 updateHub()
}
function updateHub(){
 const target=codexRows().find(r=>r.id===el('hubTarget').value)
 for(const id of ['hubTarget','hubReload','hubQuery','hubProject','oldLibrary'])el(id).disabled=hub.running
 el('hubSwitch').disabled=hub.running||!target
 text('hubStart',hub.running?'停止任务':'接着做 →')
 el('hubStart').disabled=!hub.running&&(!hub.view?.ready||target?.login!=='登录已验证'||lastState.busy||lastState.checking)
 if(!hub.running&&hub.view){
  const info=!hub.view.ready?'需等任务结束且目录可用':!target?'请先添加另一个 Codex 账号':target.login!=='登录已验证'?'请先核验接续账号的登录状态':hub.view.partial?'仅展示最近文字 · 可编辑后发送':'已载入近期文字 · 可编辑后发送'
  text('hubInfo',info)
 }
}
function refreshHub(){
 if(hub.running)return
 text('hubCount','正在读取…')
 send('activityIndex',{seq:++hub.index})
}
function showHubItems(reset=true){
 if(reset)hub.count=60
 const query=el('hubQuery').value.trim().toLowerCase(),path=el('hubProject').value
 const visible=hub.items.filter(t=>(!path||t.cwd===path)&&[t.title,t.cwd,t.source,accountTitle(t.source)].join(' ').toLowerCase().includes(query))
 const wrap=el('hubItems')
 const scroll=reset?0:wrap.scrollTop
 wrap.replaceChildren(...visible.slice(0,hub.count).map(t=>{
  const key=taskKey(t)
  const b=button('',()=>chooseTask(t),hub.item&&key===taskKey(hub.item)?'active':'')
  b.dataset.key=key
  if(t.active){b.classList.add('liveTask');add(b,'span','运行中')}
  add(b,'small',t.source+' · '+accountTitle(t.source)+'　/　'+folderLabel(t.cwd))
  add(b,'b',t.title);b.title=t.title+'\n'+t.cwd
  return b
 }))
 if(!visible.length)add(wrap,'p','未找到匹配的聊天')
 if(visible.length>hub.count)wrap.append(button('加载更多 ↓',()=>{hub.count+=60;showHubItems(false)}))
 wrap.scrollTop=scroll
 text('hubCount',visible.length+' 条'+(hub.missing?.length?' · 部分账号无法读取':''))
}
function chooseTask(t){
 if(hub.running)return
 clearTimeout(hub.timer)
 hub.item=t;hub.view=null
 for(const b of el('hubItems').children)b.classList.toggle('active',b.dataset.key===taskKey(t))
 text('hubTitle',t.title);text('hubPath',t.source+' · '+accountTitle(t.source)+'　/　'+t.cwd)
 el('hubPath').title=t.cwd
 el('hubState').classList.remove('liveTask');text('hubState','正在读取');text('hubLog','正在读取最近进度…')
 text('hubInfo','本地读取，不消耗额度')
 targetOptions();watchTask()
}
function watchTask(){
 clearTimeout(hub.timer)
 if(hub.running||!hub.item||!el('activity').open||document.hidden||el('handoff').open)return
 send('activityWatch',{seq:++hub.watch,source:hub.item.source,id:hub.item.id})
}
function activityEvent({action,serial,value:v}){
 if(action==='index'){
  if(serial!==hub.index||!el('activity').open)return
  if(v.error){text('hubCount',v.error);return}
  const same=hub.items.length===v.items.length&&hub.items.every((t,i)=>taskKey(t)===taskKey(v.items[i])&&t.title===v.items[i].title&&t.active===v.items[i].active&&t.cwd===v.items[i].cwd)
  if(same&&hub.items.length){text('hubCount',hub.items.length+' 条');return}
  hub.items=v.items;hub.missing=v.missing
  const paths=Array.from(new Set(v.items.map(t=>t.cwd).filter(Boolean)))
  const select=el('hubProject'),current=select.value
  select.replaceChildren(new Option('全部项目',''),...paths.map(path=>new Option(folderLabel(path)+'　·　'+path,path)))
  if(paths.includes(current))select.value=current
  showHubItems(false);return
 }
 if(action==='watch'){
  if(serial!==hub.watch||hub.running||!el('activity').open)return
  const log=el('hubLog')
  const follow=!hub.view||log.scrollHeight-log.clientHeight-log.scrollTop<60
  if(v.error){hub.view=null;text('hubLog',v.error);text('hubState','未能读取');updateHub();return}
  if(v.revision!==hub.view?.revision){
   hub.view=v;text('hubLog',v.text||'尚未写入可显示的消息')
   if(follow)log.scrollTop=log.scrollHeight
   el('hubState').classList.toggle('liveTask',v.status==='运行中');text('hubState',v.incomplete?'写入中':v.status==='运行中'?'运行中 · 本地记录':v.status)
   updateHub()
  }
  hub.timer=setTimeout(watchTask,v.status==='运行中'||v.incomplete?1800:6000)
  return
 }
 if(serial!==hub.job||!hub.running)return
 if(v.stage)text('hubState',v.stage)
 if(v.reply){const log=el('hubLog');log.textContent+='\n\n助手 · '+v.reply;log.scrollTop=log.scrollHeight}
 if(v.done||v.error){
  hub.running=false;hub.view=null;updateHub()
  text('hubState',v.done?'已完成':'未确认完成')
  text('hubInfo',v.error||'新任务已结束，可从左侧查看记录')
  if(v.error)el('hubLog').textContent+='\n\n'+v.error
  if(el('activity').open)refreshHub()
 }
}
let indexTimer=0
function liveIndex(){
 clearInterval(indexTimer)
 indexTimer=setInterval(()=>{
  if(!document.hidden&&el('activity').open&&!el('handoff').open&&!hub.running)
   send('activityIndex',{seq:++hub.index})
 },3500)
}
document.querySelector('[data-open=activity]').onclick=()=>{
 liveIndex()
 openPage('activity')
 if(!hub.running){targetOptions();refreshHub();if(hub.item)watchTask()}
}
el('activity').addEventListener('close',()=>{
 clearInterval(indexTimer);clearTimeout(hub.timer);hub.index++;hub.watch++
 if(!hub.running){
  hub.item=null;hub.view=null;hub.items=[]
  el('hubItems').replaceChildren();el('hubProject').replaceChildren()
  text('hubTitle','选择一条聊天');text('hubPath','');text('hubState','等待选择');text('hubLog','选择聊天查看最近进度。')
  text('hubInfo','聊天记录只在本机读取');el('hubQuery').value=''
 }
})
el('hubQuery').oninput=el('hubProject').onchange=()=>showHubItems()
el('hubTarget').onchange=updateHub
window.addEventListener('stellar-state',()=>{
 if(el('activity').open&&!el('handoff').open&&!hub.running)targetOptions()
})
click('hubReload',()=>{refreshHub();watchTask();targetOptions()})
click('oldLibrary',()=>{el('activity').close();el('activate').click()})
click('hubSwitch',()=>launch([el('hubTarget').value]))
document.addEventListener('visibilitychange',()=>{if(document.hidden)clearTimeout(hub.timer);else watchTask()})
click('hubStart',()=>{
 if(hub.running){
  ask('停止本次接续？已执行的修改不会撤销。',()=>send('activityStop'),'停止接续','停止')
  return
 }
 const target=el('hubTarget').value
 hub.expected=codexRows().find(r=>r.id===target)?.email
 if(!hub.view?.ready||!target)return
 clearTimeout(hub.timer);hub.watch++
 text('sendTitle','由 '+target+' · '+accountTitle(target)+' 接续')
 text('sendPath',hub.view.cwd)
 el('sendContext').value=hub.view.text
 el('sendPrompt').value='';el('sendWrite').checked=false
 popup('handoff');el('sendPrompt').focus()
})
el('handoff').addEventListener('close',()=>{
 el('sendContext').value='';el('sendPrompt').value=''
 if(!hub.running)watchTask()
})
click('sendNow',()=>{
 const prompt=el('sendPrompt').value.trim()
 if(!prompt){el('sendPrompt').focus();return}
 if(hub.running||!hub.view?.ready)return
 const target=el('hubTarget').value
 if(hub.expected!==codexRows().find(r=>r.id===target)?.email){
  el('handoff').close();text('hubInfo','账号发生变化，请重新选择');return
 }
 hub.running=true;hub.watch++;hub.index++
 send('activityRun',{seq:++hub.job,source:hub.item.source,id:hub.item.id,target,cwd:hub.view.cwd,revision:hub.view.revision,
  context:el('sendContext').value,prompt,write:el('sendWrite').checked})
 el('handoff').close()
 text('hubTitle',target+' · '+accountTitle(target)+' 接续');text('hubPath',hub.view.cwd)
 text('hubState','核验中');text('hubInfo','可关闭面板，任务会继续运行')
 text('hubLog','我 · '+prompt);updateHub()
})
