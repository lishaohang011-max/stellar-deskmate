'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { NativeStatusAdapter, frame, Decoder, patchStatus } = require('../native/status-adapter.cjs');
const thread = '00000000-0000-4000-8000-000000000001';
class Socket extends EventEmitter {
  writable = true; messages = [];
  write(bytes) { this.messages.push(JSON.parse(bytes.subarray(4).toString())); }
  end() { this.ended = true; }
  destroy() { this.writable = false; }
  receive(message) { this.emit('data', frame(message)); }
}
function setup() {
  const socket = new Socket(), output = [];
  const adapter = new NativeStatusAdapter({ connect: () => socket, emit: x => output.push(x), retryMs: 100000 });
  adapter.observe([thread]); socket.emit('connect');
  socket.receive({type:'response',requestId:socket.messages.at(-1).requestId,resultType:'success',result:{clientId:'observer'}});
  socket.receive({type:'response',requestId:socket.messages.at(-1).requestId,resultType:'success',handledByClientId:'owner'});
  const change = value => socket.receive({type:'broadcast',version:11,sourceClientId:'owner',method:'thread-stream-state-changed',params:{hostId:'local',conversationId:thread,change:value}});
  return {socket,output,adapter,change};
}
test('framing accepts split and coalesced messages', () => {
  const received=[], decoder=new Decoder(x=>received.push(x));
  const bytes=Buffer.concat([frame({x:1}),frame({y:2})]);
  decoder.push(bytes.subarray(0,3)); decoder.push(bytes.subarray(3));
  assert.deepEqual(received,[{x:1},{y:2}]);
});
test('status patches retain only status fields and support nested arrays', () => {
  assert.deepEqual(patchStatus({type:'active',activeFlags:['waiting']},[
    {op:'replace',path:['threadRuntimeStatus','activeFlags',0],value:'approval'},
  ]),{type:'active',activeFlags:['approval']});
  assert.deepEqual(patchStatus(null,[{op:'replace',path:[],value:{threadRuntimeStatus:{type:'idle',secret:'never'}}}]),{type:'idle'});
});
test('snapshots emit only status; unrelated patches advance revision; gaps resnapshot', () => {
  const {socket,output,adapter,change}=setup();
  change({type:'snapshot',revision:1,conversationState:{threadRuntimeStatus:{type:'active',secret:'never'},messages:['PRIVATE TRANSCRIPT']}});
  change({type:'patches',baseRevision:1,revision:2,patches:[{op:'add',path:['messages',1],value:'PRIVATE TRANSCRIPT'}]});
  assert.equal(output.length,1);
  change({type:'patches',baseRevision:2,revision:3,patches:[{op:'replace',path:['threadRuntimeStatus','type'],value:'idle'}]});
  assert.deepEqual(output.at(-1),{threadId:thread,status:{type:'idle'},revision:3});
  const count=socket.messages.length;
  change({type:'patches',baseRevision:7,revision:8,patches:[]});
  assert.equal(socket.messages.length,count+1);
  assert.equal(socket.messages.at(-1).params.following,true);
  assert.equal(output.length,2);
  change({type:'snapshot',revision:9,conversationState:{threadRuntimeStatus:{type:'active',activeFlags:['waiting']}}});
  assert.equal(output.at(-1).revision,9);
  assert.ok(!JSON.stringify(output).includes('PRIVATE'));
  adapter.close(); assert.equal(socket.messages.at(-1).params.following,false);
});
test('observer refuses discovery work and ignores other owners', () => {
  const {socket,adapter,output}=setup();
  socket.receive({type:'client-discovery-request',requestId:'request'});
  assert.deepEqual(socket.messages.at(-1),{type:'client-discovery-response',requestId:'request',response:{canHandle:false}});
  socket.receive({type:'broadcast',sourceClientId:'wrong',method:'thread-stream-state-changed',params:{hostId:'local',conversationId:thread,change:{type:'snapshot',revision:1,conversationState:{threadRuntimeStatus:{type:'active'}}}}});
  assert.equal(output.length,0); adapter.observe([]);
  assert.equal(socket.messages.at(-1).params.following,false); adapter.close();
});
