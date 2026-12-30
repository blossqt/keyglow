"""Turns NAME.parts and NAME.atlas from solid.cpp into SLUG.mesh and SLUG's pictures.

    python solid.py NAME SLUG FOLDER        needs numpy, Pillow and meshoptimizer 0.2
"""
import numpy as np,sys,json,struct,base64,os
from PIL import Image
import ctypes as C, meshoptimizer.simplifier as mo
_f=mo.lib.meshopt_simplifyWithAttributes; Z=C.c_size_t; I_=C.POINTER(C.c_uint); F_=C.POINTER(C.c_float)
_f.argtypes=[I_,I_,Z,F_,Z,Z,F_,Z,F_,Z,C.POINTER(C.c_ubyte),Z,C.c_float,C.c_uint,F_]; _f.restype=Z
from pathlib import Path
name,slug,out=sys.argv[1],sys.argv[2],Path(sys.argv[3]); out.mkdir(parents=True,exist_ok=True)
A=2048
raw=np.fromfile(name+'.atlas',np.float32); t=raw[:A*A*11].reshape(A,A,11); hol=raw[A*A*11:].reshape(A//4,A//4)
hol=np.asarray(Image.fromarray(hol).resize((A,A),Image.BILINEAR))
enc=lambda v:np.clip(v*255+.5,0,255).astype(np.uint8)
base=enc(np.clip(t[...,:3],0,1)**(1/2.2)); Image.fromarray(base).save(out/f'{slug}-colour.png',optimize=False)
ao=np.clip(t[...,3]*(t[...,6]*hol+1-t[...,6]),0,1)
mat=np.stack([enc(ao),enc(t[...,4]/.25),enc(np.clip(t[...,5]/32,.13,1)*t[...,6])],-1); Image.fromarray(mat).save(out/f'{slug}-material.png')
rng=np.random.default_rng(1); n=t[...,7:10]
n8=np.clip((n*.5+.5)*255+rng.random(n.shape),0,255).astype(np.uint8); Image.fromarray(n8).save(out/f'{slug}-normal.png')
if t[...,10].max()>.01: Image.fromarray(enc(np.clip(t[...,10],0,1)**(1/2.2))).save(out/f'{slug}-light.png')
f=open(name+'.parts','rb'); V=[];I=[];o=0
target={0:110000,1:20000,2:3648,3:5000,4:5000,5:4000,6:5000}
while h:=f.read(16):
    m,nu,nv,w=struct.unpack('4i',h); v=np.frombuffer(f.read((nu+1)*(nv+1)*20),np.float32).reshape(-1,5).copy()
    a=(np.arange(nv)[:,None]*(nu+1)+np.arange(nu)).ravel(); idx=np.stack([a,a+1,a+nu+2,a,a+nu+2,a+nu+1],-1).reshape(-1).astype(np.uint32)
    p=v[idx.reshape(-1,3),:3]; ar=np.linalg.norm(np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0]),axis=1); 
    if m!=0 : idx=idx.reshape(-1,3)[ar>1e-9].ravel()
    W=2.5 if m==0 else .5
    d=np.zeros_like(idx)
    k=mo.simplify_with_attributes(d,idx,np.ascontiguousarray(v[:,:3]),np.ascontiguousarray(v[:,3:5]),np.array([W,W],np.float32),target_index_count=target[m]*3,target_error=.0004)
    d=d[:k]; use,inv=np.unique(d,return_inverse=True); V.append(v[use]); I.append(inv.astype(np.uint32)+o); o+=len(use); print('part',m,len(idx)//3,'->',k//3)
V=np.concatenate(V).astype('<f4'); I=np.concatenate(I).astype('<u4')
open(out/f'{slug}.mesh','wb').write(struct.pack('<4sIII',b'KGM1',len(V),len(I),0)+V.tobytes()+I.tobytes()); print(len(V),'vertices',len(I)//3,'triangles')
