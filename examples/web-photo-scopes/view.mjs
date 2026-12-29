/** Coalesce input bursts. Read the current controls at paint time, not an old snapshot. */
export function latestFrame(paint,request=callback=>requestAnimationFrame(callback)) {
  let pending=false;
  return ()=>{if(!pending){pending=true;request(()=>{pending=false;paint();});}};
}

// Presentation only. Both timing paths use exactly the same Canvas drawing code.
export function makePlots(hist,wave) {
  const h=hist.getContext('2d'),w=wave.getContext('2d');
  let raster;
  return (counts,cols,mode)=>{
    if(mode&1){
      h.clearRect(0,0,256,128);
      let peak=1;for(let i=0;i<256;i++)peak=Math.max(peak,counts[i]);
      h.fillStyle='#ffd085';
      for(let i=0;i<256;i++){
        const v=128*counts[i]/peak;h.fillRect(i,128-v,1,v);
      }
    }
    if(mode&2){
      if(!raster||raster.width!==cols){wave.width=cols;raster=w.createImageData(cols,256);}
      let peak=1;for(let i=256;i<counts.length;i++)peak=Math.max(peak,counts[i]);
      const scale=255/Math.log1p(peak),a=raster.data;
      for(let x=0;x<cols;x++)for(let y=0;y<256;y++){
        const p=((255-y)*cols+x)*4;
        a[p]=126;a[p+1]=236;a[p+2]=209;a[p+3]=Math.log1p(counts[256+x*256+y])*scale;
      }
      w.putImageData(raster,0,0);
    }
  };
}
