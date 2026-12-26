// Independent, ordinary browser JS reference for the same editor.
const encoder=new TextEncoder(),ready='Preview updated locally.';
export function analyze(s){
  if(s.length>65536||!s.isWellFormed())return null;
  const bytes=encoder.encode(s).length;if(bytes>65536)return null;
  const lines=s.replace(/^\uFEFF/,'').split(/\r\n|[\r\n]/);
  let longest=0;
  for(const line of lines){let n=0;for(const _ of line)n++;if(n>longest)longest=n;}
  const preview=lines.map(line=>line.replace(/^(?:#{1,6} |> )/,'')).join('\n');
  return {preview,bytes,longest,outbytes:encoder.encode(preview).length};
}
export function mountReference(root,{onError=()=>{}}={}){
  const get=id=>root.querySelector('[data-ci^="'+id+' "]'),source=get(1),
    output=get(2),numbers=[get(3),get(4),get(5)],status=get(6);
  let composing=false,committed=null;
  function refresh(){
    const value=analyze(source.value);
    if(!value){status.textContent='Invalid or oversized text. Last valid preview kept.';return;}
    for(const [i,v] of [value.bytes,value.longest,value.outbytes].entries())numbers[i].textContent=String(v);
    status.textContent=ready;output.textContent=value.preview;
  }
  const input=e=>{
    if(composing||e.isComposing)return;
    const skip=committed===source.value;committed=null;if(!skip)refresh();
  };
  const start=()=>{composing=true;committed=null;};
  const end=()=>{composing=false;committed=source.value;refresh();};
  const listeners=[['input',input],['compositionstart',start],['compositionend',end]];
  const guarded=listeners.map(([k,f])=>[k,e=>{try{f(e);}catch(error){destroy();onError(error);}}]);
  function destroy(){for(const [k,f] of guarded)source.removeEventListener(k,f);}
  refresh();for(const [k,f] of guarded)source.addEventListener(k,f);
  return {destroy};
}
