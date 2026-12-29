/** One pass, row-major, identical integer scaling. Caller supplies reusable bins. */
export function reference(rgba,bins,width,height,columns,mode) {
  if(![width,height,columns,mode].every(Number.isInteger)||width<1||width>8192||height<1||height>8192||
    columns<1||columns>128||columns>width||mode<0||mode>3||
    rgba.length!==width*height*4||bins.length!==(columns+1)*256)return -1;
  bins.fill(0);
  if(!mode)return 0;
  let phase=0,column=0;
  for(let k=0;k<rgba.length;k+=4){
    const y=(54*rgba[k]+183*rgba[k+1]+19*rgba[k+2]+128)>>>8;
    if(mode!==2)bins[y]++;
    if(mode!==1){
      bins[(column+1)*256+y]++;
      phase+=columns;
      if(phase>=width){phase-=width;if(++column===columns)column=0;}
    }
  }
  return width*height;
}
