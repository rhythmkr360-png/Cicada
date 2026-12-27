// Check the public draw boundary with the real host and deterministic Canvas
// doubles. Real Chromium pixel parity and costs are tested separately.
import assert from 'node:assert/strict';
import {canvasImports} from '../web/cicada-canvas.mjs';
import {openStage} from '../web/cicada-stage.mjs';
import {fixture} from './stage_mock.mjs';

const fresh=()=>{const f=fixture(),trace=[];
 for(const k of ['clearRect','fillRect','beginPath','arc','fill','stroke','moveTo','lineTo'])f.ctx[k]=(...v)=>trace.push([k,...v]);
 for(const k of ['lineWidth','fillStyle','strokeStyle'])Object.defineProperty(f.ctx,k,{set:v=>trace.push([k,v])});
 return {f,trace};};
const fail=e=>{throw e;};
const config={
 clear:[4,8,12,.75],line:[1,2,3,4,1,4,8,12,.75],
 circle:[1,2,3,4,8,12,.75],rect:[1,2,3,4,4,8,12,.75],
};
function runFrame(f,active,fn){
 const stage=openStage(f.root,f.canvas,active,fail);
 try{stage.start(()=>fn(stage.imports['cicada.browser']));}
 finally{stage.destroy();}
}
const test=process.argv[2];
if(test==='validation') {
 const {f,trace}=fresh();
 runFrame(f,()=>{},ink=>{
  for(const [k,args] of Object.entries(config)){
   assert.equal(ink[k](...args),0n);
   for(let i=0;i<args.length;i++)for(const bad of [NaN,Infinity,-Infinity,1e6+1,-1e6-1,'5',null,undefined,Symbol('not a number')]){
    const b=args.slice();b[i]=bad;const size=trace.length;
    assert.equal(ink[k](...b),-1n,k+' invalid '+i);
    assert.equal(trace.length,size,'invalid draw must be side-effect free');
   }
   assert.equal(ink[k](...args.slice(1)),-1n);
   assert.equal(ink[k](...args,0,NaN),-1n);
   assert.equal(ink[k](...args,0),0n);
  }
  assert.equal(ink.rect(-1e6,1e6,0,0,1e6,-1e6,0,1e6),0n);
  assert.equal(ink.line(1,2,3,4,-0,1,2,3,1),-1n);
  assert.equal(ink.circle(1,2,-0,1,2,3,1),0n);
  assert.equal(ink.rect(1,2,-1,0,1,2,3,1),-1n);
  assert.equal(ink.cos(-0),Math.cos(-0));assert(Object.is(ink.sin(-0),-0));
  assert.equal(ink.atan2(1,-0),Math.atan2(1,-0));
 });
 // The original --browser import does not inherit the stage's magnitude limit.
 const legacy=canvasImports(f.ctx,()=>({width:3,height:4}))['cicada.browser'];
 assert.equal(legacy.rect(1e7,-1e7,0,0,1e12,-2e6,2,1),0n);
 assert.equal(legacy.clear(1,2,3,1,NaN),0n);
 assert.equal(legacy.circle(0,0,NaN,1,2,3,1),-1n);
} else if(test==='style') {
 const {f,trace}=fresh(),a=[-10,20.125,290,.375],color='rgba(0, 20.125, 255, 0.375)';
 runFrame(f,()=>{},ink=>{
  ink.line(1,2,3,4,2,...a);ink.circle(3,4,2,...a);
  f.ctx.strokeStyle='magenta';f.ctx.fillStyle='lime'; // unrelated page drawing
  ink.line(1,2,3,4,2,...a);ink.rect(1,2,3,4,...a);ink.clear(...a);
  const expected=[
   ['beginPath'],['moveTo',1,2],['lineTo',3,4],['lineWidth',2],['strokeStyle',color],['stroke'],
   ['beginPath'],['arc',3,4,2,0,Math.PI*2],['fillStyle',color],['fill'],
   ['strokeStyle','magenta'],['fillStyle','lime'],
   ['beginPath'],['moveTo',1,2],['lineTo',3,4],['lineWidth',2],['strokeStyle',color],['stroke'],
   ['fillStyle',color],['fillRect',1,2,3,4],['clearRect',0,0,100,50],['fillStyle',color],['fillRect',0,0,100,50],
  ];assert.deepEqual(trace,expected);
  trace.length=0;
  // Repeated clear/line after warm-up must still restore both styles and paint.
  f.ctx.strokeStyle='salmon'; f.ctx.fillStyle='ivory';
  ink.line(1,2,3,4,2,...a); ink.clear(...a);
  assert.deepEqual(trace,[['strokeStyle','salmon'],['fillStyle','ivory'],
   ['beginPath'],['moveTo',1,2],['lineTo',3,4],['lineWidth',2],['strokeStyle',color],['stroke'],
   ['clearRect',0,0,100,50],['fillStyle',color],['fillRect',0,0,100,50]]);
  // After each cache hit, switching exactly one component must not reuse the old string.
  for(let i=0;i<4;i++){const b=[0,20.125,250,.375];b[i]+=.125;
   assert.equal(ink.line(1,2,3,4,1,...b),0n);
   assert.equal(trace.at(-2)[1],'rgba('+b.join(', ')+')');
   assert.equal(ink.line(1,2,3,4,1,...a),0n);assert.equal(trace.at(-2)[1],color);}
  assert.equal(ink.rect(0,0,0,0,-0,1,2,0),0n);assert.equal(ink.rect(0,0,0,0,0,1,2,-0),0n);
  assert.equal(trace.at(-2)[1],'rgba(0, 1, 2, 0)');
 });
} else if(test==='guards') {
 const {f,trace}=fresh();let enabled=true,calls=0;
 const stage=openStage(f.root,f.canvas,()=>{calls++;if(!enabled)throw Error('unavailable');},fail);
 const ink=stage.imports['cicada.browser'];
 try{
  enabled=false;
  for(const k of ['sin','cos','atan2',...Object.keys(config)])assert.throws(()=>ink[k](0),/unavailable/);
  enabled=true;assert.throws(()=>ink.clear(1,2,3,1),/outside frame/);
  stage.start(()=>{
   const begin=calls;
   assert.equal(ink.clear(...config.clear),0n);
   // Checking the mount on each draw detects a change during this very frame,
   // even when cached color and geometry would otherwise be accepted.
   f.canvas.setAttribute('data-ci','94');
   assert.throws(()=>ink.clear(...config.clear),/no longer in its mount/);
   f.canvas.removeAttribute('data-ci');
   for(let i=1;i<8192;i++)assert.equal(ink.clear(NaN,0,0,1),-1n);
   assert.throws(()=>ink.clear(NaN,0,0,1),/draw limit/);
   assert.equal(calls-begin,8194);assert.equal(trace.length,3);
  });
 }finally{stage.destroy();}
} else throw Error('unknown draw contract case');
