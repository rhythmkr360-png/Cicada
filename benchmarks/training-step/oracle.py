"""Independent scalar network calculus. Build each parameter gradient by summing
over samples (not the sample-wise outer-product updates used by the benchmark).
For binary64 matching, add each term separately in the documented order.
"""
import random,struct
def blob(x):return struct.pack('<%dd'%len(x),*x)
def inputs(n):
 r=random.Random(2784671)
 def vals(k,den):return [r.randint(-15,15)/den for _ in range(k)]
 # Odd sub-unit hidden biases avoid the kinks of ReLU at initial parameters.
 w=vals(8192,128)+vals(512,128)+[(2*r.randint(-7,7)+1)/4096 for _ in range(64)]+vals(8,128)
 return vals(n*128,32),vals(n*8,32),w
def dot(a,b,s=0.):
 for x,y in zip(a,b):s+=x*y
 return s
def forward(x,t,w):
 n=len(x)//128;a=[x[i:i+128] for i in range(0,len(x),128)];v=[w[k:k+128] for k in range(0,8192,128)];q=[w[k:k+64] for k in range(8192,8704,64)]
 h=[[max(0.,dot(record,row,bias)) for row,bias in zip(v,w[8704:8768])] for record in a]
 y=[dot(z,row,bias) for z in h for row,bias in zip(q,w[8768:])]
 dy=[a-b for a,b in zip(y,t)];return a,h,y,dy,dot(dy,dy)*(.5/n)
def grad(x,t,w):
 a,h,y,d,loss=forward(x,t,w);n=len(a);ds=[d[i:i+8] for i in range(0,len(d),8)]
 # Compute individual hidden adjoints using transposed columns.
 q=[w[k:8704:64] for k in range(8192,8256)]
 dh=[[dot(delta,col) if hi[j]>0. else 0. for j,col in enumerate(q)] for hi,delta in zip(h,ds)]
 dscols=list(zip(*ds));dhcols=list(zip(*dh));xs=list(zip(*a));hs=list(zip(*h))
 g=[dot(col,xc) for col in dhcols for xc in xs]+[dot(col,hc) for col in dscols for hc in hs]
 g+=[dot(col,[1.]*n) for col in dhcols]+[dot(col,[1.]*n) for col in dscols]
 return g,y,loss
def results(n):
 x,t,w=inputs(n);ws=w[:];losses=[]
 for _ in range(4):
  g,y,l=grad(x,t,ws);losses.append(l);lr=.0078125/n;ws=[v-lr*gg for v,gg in zip(ws,g)]
 assert all(a>b for a,b in zip(losses,losses[1:])),losses
 return [blob(v) for v in (x,t,w)],[blob(v) for v in (ws,g,losses,y)],losses
def check_gradient():
 x,t,w=inputs(5);g,_,_=grad(x,t,w);eps=2.**-23;checks={}
 for lo,hi in [(0,8192),(8192,8704),(8704,8768),(8768,8776)]:
  for j in sorted(range(lo,hi),key=lambda k:abs(g[k]),reverse=True)[:3]:
   w[j]+=eps;p=forward(x,t,w)[-1];w[j]-=2*eps;m=forward(x,t,w)[-1];w[j]+=eps
   fd=(p-m)/(2*eps);exact=g[j]/5;assert abs(fd-exact)<2e-8,(j,fd,exact)
   checks[j]=[fd,exact]
 return checks
