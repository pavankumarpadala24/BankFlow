// Node 24. Load the exact TypeScript used by Angular, with simulated API replies.
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import assert from 'node:assert/strict';
const load = file=> import('data:text/javascript;base64,'+Buffer.from(stripTypeScriptTypes(
  readFileSync('frontend/src/'+file+'.ts','utf8'))).toString('base64'));
const {SessionClient}=await load('session');
const {Desk}=await load('desk');
const client=new SessionClient();
let expired=false, requests=[];
client.expired=()=>{expired=true;};
const reply=(data,status=200)=>({ok:status===200,status,json:async()=>data});
globalThis.fetch=async(path,options)=>{
  requests.push([path,options]);
  if(path==='/api/login'){
    const {username,password}=JSON.parse(options.body);
    if(password!=='test')return reply({},401);
    return reply({username,role:username==='maya'?'MAKER':'CHECKER',token:'fixture',expiresAt:new Date(Date.now()+900000).toISOString()});
  }
  if(path==='/api/snapshot')return reply({accounts:[],events:[],transfers:[],dailyCap:50000000,highValue:10000000,remaining:{}});
  if(path==='/api/transfers')return reply({id:options.headers['Idempotency-Key'],status:'PENDING'});
  return reply({},401);
};
await assert.rejects(client.call('/snapshot'));
await assert.rejects(client.login('maya','invalid'));
assert.equal(client.current,undefined);
const maker=await client.login('maya','test');
const desk=new Desk(client.call);
desk.role=maker.role; await desk.refresh();
assert.ok(desk.maker);
desk.open();desk.amount='10000';desk.memo='Employee Salary';
await desk.send();
assert.match(desk.notice,/Sent for review/);
const [,options]=requests.find(([p])=>p==='/api/transfers');
assert.equal(options.headers.Authorization,'Bearer fixture');
assert.equal(JSON.parse(options.body).amount,1000000);
assert.equal(options.headers['Idempotency-Key'],desk.key);
client.clear();
await assert.rejects(client.call('/snapshot'));
desk.role=(await client.login('ravi','test')).role;
assert.ok(!desk.maker);
await assert.rejects(client.call('/expired'));
assert.ok(expired && !client.current);
console.log('Client session, role, sign-out, transfer and HTTP 401 checks passed.');
const actions=[];
const reviewDesk=new Desk(async(path,body)=>{
  if(path==='/snapshot') return {accounts:[],transfers:[],events:[],remaining:{},dailyCap:50000000,highValue:10000000};
  actions.push(body);
  return {id:'11111111', status:'REJECTED'};
});
reviewDesk.role='CHECKER';
const item={id:'11111111',flags:['High value'],status:'PENDING',order:{amount:10000000}};
reviewDesk.data.transfers=[item,{...item,id:'22222222',flags:[]}];
reviewDesk.filter='Flagged';
assert.equal(reviewDesk.alerts,1);
assert.equal(reviewDesk.rows.length,1);
reviewDesk.open(item);
await reviewDesk.send('APPROVE');
assert.equal(actions.length,0);
reviewDesk.note='    Review completed    ';
await reviewDesk.send('REJECT');
assert.deepEqual(actions,[{decision:'REJECT',note:'Review completed'}]);
assert.equal(reviewDesk.dialog,false);
console.log('Flagged filter, note validation and submission passed.');
