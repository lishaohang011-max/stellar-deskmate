#!/usr/bin/env node
'use strict';
// Read-only first-party Windows desktop IPC status observer. No credentials,
// model requests, transcript persistence, or work/approval ownership.
const net = require('node:net');
const crypto = require('node:crypto');
const readline = require('node:readline');
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
function frame(message) {
  const body = Buffer.from(JSON.stringify(message));
  const header = Buffer.alloc(4); header.writeUInt32LE(body.length);
  return Buffer.concat([header, body]);
}
class Decoder {
  constructor(receive) { this.receive=receive; this.pending=Buffer.alloc(0); }
  push(bytes) {
    this.pending=Buffer.concat([this.pending,bytes]);
    while(this.pending.length>=4) {
      const size=this.pending.readUInt32LE(0);
      if(!size || size>64*1024*1024) throw new Error('Invalid frame');
      if(this.pending.length<size+4) return;
      const message=JSON.parse(this.pending.subarray(4,size+4).toString('utf8'));
      // Release the frame backing store after consumption, including snapshots.
      this.pending=this.pending.length===size+4?Buffer.alloc(0):this.pending.subarray(size+4); this.receive(message);
    }
  }
}
function cleanStatus(value) {
  if(!value || typeof value.type!=='string') return null;
  const status={type:value.type};
  if(Array.isArray(value.activeFlags) && value.activeFlags.every(x=>typeof x==='string')) status.activeFlags=[...value.activeFlags];
  return status;
}
// Only reconstruct the tiny status subtree. Never retain transcript patches.
function patchStatus(previous, patches) {
  let status=previous ? structuredClone(previous) : null;
  for(const patch of patches) {
    if(!Array.isArray(patch.path)) throw new Error('Invalid patch');
    const path=patch.path;
    if(path.length===0) { status=cleanStatus(patch.value?.threadRuntimeStatus); continue; }
    if(path[0]!=='threadRuntimeStatus') continue;
    if(path.length===1) { status=patch.op==='remove'?null:cleanStatus(patch.value); continue; }
    if(!status) throw new Error('Missing status');
    if(path[1]==='type' && path.length===2) {
      if(patch.op==='remove') delete status.type; else status.type=patch.value;
    } else if(path[1]==='activeFlags') {
      if(path.length===2) {
        if(patch.op==='remove') delete status.activeFlags; else status.activeFlags=structuredClone(patch.value);
      } else if(path.length===3 && Array.isArray(status.activeFlags)) {
        const i=Number(path[2]);
        if(!Number.isInteger(i) || i<0 || i>status.activeFlags.length) throw new Error('Invalid index');
        if(patch.op==='remove') status.activeFlags.splice(i,1);
        else if(patch.op==='add') status.activeFlags.splice(i,0,patch.value);
        else status.activeFlags[i]=patch.value;
      } else throw new Error('Invalid status patch');
    }
  }
  return cleanStatus(status);
}
class NativeStatusAdapter {
  constructor({connect=()=>net.connect('\\\\.\\pipe\\codex-ipc'),emit=x=>process.stdout.write(JSON.stringify(x)+'\n'),diagnostic=()=>{},retryMs=15000}={}) {
    this.connect=connect; this.emit=emit; this.diagnostic=diagnostic; this.retryMs=retryMs;
    this.threads=new Map(); this.requests=new Map(); this.closed=false;
    this.timer=setInterval(()=>this.refresh(),retryMs); this.timer.unref();
    this.open();
  }
  open() {
    if(this.closed) return;
    this.clientId=null; this.requests.clear();
    let socket;
    try{socket=this.socket=this.connect();}catch{this.reconnect=setTimeout(()=>this.open(),Math.min(this.retryMs,1000));return;}
    const initializeTimeout=setTimeout(()=>{if(!this.clientId)socket.destroy();},5000);
    initializeTimeout.unref();
    const decoder=new Decoder(message=>this.receive(message));
    socket.on('connect',()=>this.request('initialize',{clientType:'desktop'},null,0));
    socket.on('data',bytes=>{try{decoder.push(bytes);}catch{this.diagnostic('Invalid native IPC frame');socket.destroy();}});
    socket.on('error',()=>{this.diagnostic('Native IPC unavailable');socket.destroy();});
    socket.on('close',()=>{
      clearTimeout(initializeTimeout);
      if(this.socket!==socket || this.closed) return;
      this.socket=null; this.clientId=null; this.requests.clear();
      for(const [id,state] of this.threads) {
        if(state.status) this.emit({threadId:id,status:{type:'notLoaded'}});
        state.ownerId=null;state.revision=null;state.status=null;state.discovering=false;state.awaiting=false;
      }
      this.reconnect=setTimeout(()=>this.open(),Math.min(this.retryMs,1000));
    });
  }
  send(message) { if(this.socket?.writable) this.socket.write(frame(message)); }
  request(method,params,threadId,version=1) {
    const requestId=crypto.randomUUID();
    this.requests.set(requestId,{method,threadId,at:Date.now()});
    this.send({type:'request',requestId,sourceClientId:this.clientId||'uninitialized',version,method,params});
  }
  following(threadId,state,following) {
    if(!state.ownerId || !this.clientId) return;
    this.send({type:'broadcast',sourceClientId:this.clientId,version:1,method:'thread-stream-following-changed',targetClientIds:[state.ownerId],params:{hostId:'local',conversationId:threadId,following}});
  }
  observe(ids) {
    if(!Array.isArray(ids)||ids.length>512||ids.some(id=>typeof id!=='string'||!UUID.test(id))) throw new Error('Expected observe UUID array');
    const wanted=new Set(ids);
    for(const [id,state] of this.threads) if(!wanted.has(id)) {this.following(id,state,false);this.threads.delete(id);}
    for(const id of wanted) if(!this.threads.has(id)) this.threads.set(id,{ownerId:null,revision:null,status:null,discovering:false,awaiting:false});
    this.refresh();
  }
  discover(id,state) {
    if(!this.clientId||state.discovering) return;
    state.discovering=true; this.request('thread-owner-discovery',{hostId:'local',conversationId:id},id);
  }
  refresh() {
    if(this.closed||!this.clientId) return;
    for(const [key,value] of this.requests) if(Date.now()-value.at>this.retryMs) {this.requests.delete(key);const state=this.threads.get(value.threadId);if(state) state.discovering=false;}
    for(const [id,state] of this.threads) this.discover(id,state);
  }
  resnapshot(id,state) {if(!state.awaiting){state.awaiting=true;this.following(id,state,true);}}
  receive(message) {
    if(this.closed) return;
    if(message.type==='client-discovery-request') {
      this.send({type:'client-discovery-response',requestId:message.requestId,response:{canHandle:false}}); return;
    }
    if(message.type==='response') {
      const pending=this.requests.get(message.requestId); if(!pending) return;
      this.requests.delete(message.requestId);
      if(pending.method==='initialize') {
        if(message.resultType==='success'&&typeof message.result?.clientId==='string') {this.clientId=message.result.clientId;this.refresh();}
        else this.socket.destroy(); return;
      }
      const state=this.threads.get(pending.threadId); if(!state) return; state.discovering=false;
      if(message.resultType!=='success'||typeof message.handledByClientId!=='string') return;
      if(state.ownerId!==message.handledByClientId) {
        this.following(pending.threadId,state,false);
        state.ownerId=message.handledByClientId;state.revision=null;state.status=null;state.awaiting=false;
        this.resnapshot(pending.threadId,state);
      } else if(state.revision===null) {state.awaiting=false;this.resnapshot(pending.threadId,state);}
      return;
    }
    if(message.type!=='broadcast') return;
    if(message.method==='client-status-changed'&&message.params?.status==='disconnected') {
      for(const [id,state] of this.threads) if(state.ownerId===message.params.clientId) {
        if(state.status) this.emit({threadId:id,status:{type:'notLoaded'}});
        state.ownerId=null;state.revision=null;state.status=null;state.awaiting=false;this.discover(id,state);
      } return;
    }
    const params=message.params, id=params?.conversationId, state=this.threads.get(id);
    if(!state||params.hostId!=='local') return;
    if(message.method==='thread-stream-following-status-requested') {
      if(state.ownerId===message.sourceClientId) this.following(id,state,true); else this.discover(id,state);
      return;
    }
    if(message.method!=='thread-stream-state-changed'||message.version!==11||message.sourceClientId!==state.ownerId) return;
    const change=params.change; if(!Number.isSafeInteger(change?.revision)||change.revision<0) return;
    let status;
    if(change.type==='snapshot') {
      if(state.revision!==null&&change.revision<state.revision) return;
      status=cleanStatus(change.conversationState?.threadRuntimeStatus);state.awaiting=false;
    } else if(change.type==='patches') {
      if(state.revision!==null&&change.revision<=state.revision) return;
      if(state.awaiting) return;
      if(state.revision===null||change.baseRevision!==state.revision||!Array.isArray(change.patches)) {this.resnapshot(id,state);return;}
      try{status=patchStatus(state.status,change.patches);}catch{this.resnapshot(id,state);return;}
    } else return;
    const changed=JSON.stringify(status)!==JSON.stringify(state.status);
    state.revision=change.revision;state.status=status;
    if(status&&(changed||change.type==='snapshot')) this.emit({threadId:id,status,revision:state.revision});
  }
  close() {
    if(this.closed) return;
    for(const [id,state] of this.threads) this.following(id,state,false);
    this.closed=true;clearInterval(this.timer);clearTimeout(this.reconnect);
    const socket=this.socket;if(socket){socket.end();const stop=setTimeout(()=>socket.destroy(),250);stop.unref();}
    this.threads.clear();this.requests.clear();
  }
}
module.exports={NativeStatusAdapter,frame,Decoder,patchStatus};
if(require.main===module) {
  if(process.platform!=='win32'){process.stderr.write('Windows desktop IPC is required.\n');process.exitCode=2;}
  else {
    const adapter=new NativeStatusAdapter({diagnostic:text=>process.stderr.write(text+'\n')});
    const input=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
    input.on('line',line=>{try{const command=JSON.parse(line);adapter.observe(command.observe);}catch{process.stderr.write('Expected JSON line with observe UUID array.\n');}});
    input.on('close',()=>adapter.close());
    process.on('SIGINT',()=>{input.close();adapter.close();});
    process.on('SIGTERM',()=>{input.close();adapter.close();});
    process.stdout.on('error',()=>{input.close();adapter.close();});
  }
}
