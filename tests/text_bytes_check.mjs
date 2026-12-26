// Independent JS oracles. All calls execute real compiled Wasm.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {openCompactArrays} from '../web/cicada-compact.mjs';
const a=await openCompactArrays(fs.readFileSync(process.argv[2]));
const encode=s=>new TextEncoder().encode(s);
const decode=bytes=>new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes);
const run=(f,...args)=>a.run(f,...args.map(v=>typeof v==='number'?BigInt(v):v));
const buf=bytes=>{const h=a.allocate('I',bytes.length,'u8');h.write(bytes);return h;};
const out=(n,k='u8')=>a.allocate('I',n,k);
const outline=s=>s.replace(/^\uFEFF/,'').split(/\r\n|[\r\n]/).map(s=>s.replace(/^(?:#{1,6} |> )/,'')).join('\n');
let rng=1987;const rnd=()=>rng=(Math.imul(rng,1664525)+1013904223)>>>0;
const clean=['','\n','a\r','\r\n\r','\uFEFF','\uFEFF\uFEFF# lead','# title\r\n> quoted\nlast','####### keep\r###### remove\n',
 '\uFEFF# Title\r\n\r\n> 字 — ₹50 🐍 e\u0301\r\nRoom #7, 2 * 3.\nLast line','\0\x7f\u0080\u07ff\u0800\ud7ff\ue000\uffff\u{10000}\u{10ffff}'];
for(let i=0;i<72;i++){let s='';for(let j=0;j<i%19;j++){let cp=rnd()%0x110000;if(cp>=0xd800&&cp<=0xdfff)cp=10;s+=String.fromCodePoint(cp);}clean.push((i%3?'# ':'> ')+s+'\r\n\uFEFF'+s);}
const bad=[[0x80],[0xc0,0x80],[0xc1,0xbf],[0xe0,0x9f,0xbf],[0xed,0xa0,0x80],[0xf0,0x8f,0xbf,0xbf],[0xf4,0x90,0x80,0x80],
 [0xf5,0x80,0x80,0x80],[0xff],[0xe1,0x80],[0xf1,0x80,0x80],[0xef,0xbb],[0xc2,65],[0xed,0x9f,0xff],[0x61,0xf1,0x80,0x41,0x80]];
const cases=[...clean.map(encode),...bad.map(x=>Uint8Array.from(x))];
for(let i=0;i<300;i++)cases.push(Uint8Array.from({length:rnd()%17},()=>rnd()>>>24));
for(const bytes of cases){
 const b=buf(bytes),n=bytes.length,d=out(n+2);let s,valid=true;
 try{s=decode(bytes);}catch{valid=false;}
 assert.equal(run('scalarCount',b,0,n),BigInt(valid?[...s].length:-1));
 const folded=valid?encode(outline(s)):null,rows=valid?s.replace(/^\uFEFF/,'').split(/\r\n|[\r\n]/):[];
 assert.equal(run('longestLine',b),BigInt(valid?Math.max(...rows.map(line=>[...line].length)):-1));
 const sent=new Uint8Array(n+2).fill(173);d.write(sent);
 assert.equal(run('plainOutline',b,d),BigInt(valid?folded.length:-1));
 const expected=sent.slice();if(valid)expected.set(folded);
 assert.deepEqual(d.readInto(new Uint8Array(n+2)),expected);
 if(valid&&folded.length){const small=out(folded.length-1),before=new Uint8Array(small.length).fill(73);small.write(before);
  assert.equal(run('plainOutline',b,small),-2n);assert.deepEqual(small.readInto(new Uint8Array(small.length)),before);small.close();}
 if(valid){
  let i=0;for(const c of s){const len=encode(c).length;assert.equal(run('atScalar',b,i,n),BigInt(c.codePointAt(0)));
   if(len>1){assert.equal(run('atScalar',b,i,i+len-1),-1n);assert.equal(run('atScalar',b,i+1,n),-1n);}i+=len;}
 }
 assert.equal(run('atScalar',b,n,n),-1n);assert.equal(run('scalarCount',b,n,n),0n);
 for(const [lo,hi] of [[-1,n],[1,0],[0,n+1],[9223372036854775807n,n]])assert.equal(run('scalarCount',b,lo,hi),-1n);
 d.close();b.close();
}
// Fixed decimals are exact even above Number.MAX_SAFE_INTEGER. No exponents,
// invisible Unicode whitespace, rounding, sign or out-of-range i64.
const values=['',' \t','1','0.001','001.20','1.','1e1','０','+1','.1','1 1','1.000','0001.1234','9223372036854775807',
 '9223372036854775808','9223372036854775.807','9223372036854775.808','9.223372036854775807','9.223372036854775808','0'.repeat(400)+'2'];
for(let i=0;i<300;i++)values.push(String(rnd())+(i%2?'.'+String(rnd()).slice(0,1+rnd()%9):''));
for(const v of values){const b=buf(encode(v));for(const places of [-1,0,1,2,3,9,18,19]){
 let e=-1n;const m=/^([0-9]+)(?:\.([0-9]+))?$/.exec(v.replace(/^[ \t]+|[ \t]+$/g,''));
 if(m&&places>=0&&places<=18&&(m[2]?.length||0)<=places){
  e=BigInt(m[1]+(m[2]||'').padEnd(places,'0'));if(e>(1n<<63n)-1n)e=-1n;
 }
 assert.equal(run('fixedValue',b,0,b.length,places),e,v+' / '+places);
}b.close();}
const raw=buf(encode('\uFEFF1.0\n\t \r\n2\r3')), dst=out(4,'i64');
dst.write(BigInt64Array.of(7n,7n,7n,7n));
assert.equal(run('records',raw,dst,2,0,300,2),-2n);
assert.deepEqual([...dst.readInto(new BigInt64Array(4))],[100n,200n,7n,7n]);
assert.equal(run('records',raw,dst,2,0,300,4),3n);assert.equal(run('records',raw,dst,2,101,300,4),-1n);
for(const cfg of [[-1,0,9,1],[0,-1,9,1],[0,10,9,1],[0,0,9,-1]])assert.equal(run('records',raw,dst,...cfg),-1n);
assert.throws(()=>run('records',raw,raw,0,0,9,1));dst.close();raw.close();
const w=out(4,'i64'),z=out(2);w.write(BigInt64Array.of(65n,500n,-1n,66n));z.write(Uint8Array.of(7,9));
assert.equal(run('scalarCount',w,0,2),-1n);assert.equal(run('copyBytes',w,0,2,z,0),-1n);
assert.deepEqual(z.readInto(new Uint8Array(2)),Uint8Array.of(7,9));
assert.equal(run('copyBytes',w,0,1,z,2),-2n);assert.equal(run('copyBytes',w,2,1,z,0),-1n);
assert.equal(run('copyBytes',w,3,4,z,1),1n);assert.deepEqual(z.readInto(new Uint8Array(2)),Uint8Array.of(7,66));
const aliased=buf(Uint8Array.of(1,2,3,4));
assert.throws(()=>run('copyBytes',aliased,0,3,aliased,1));
assert.deepEqual(aliased.readInto(new Uint8Array(4)),Uint8Array.of(1,2,3,4));aliased.close();
w.close();z.close();
