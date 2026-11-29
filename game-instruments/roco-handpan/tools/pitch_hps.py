# -*- coding: utf-8 -*-
"""用谐波求和（HPS）+ 对数扫频估计单音基频，专门解决打击乐的八度误判。"""
from __future__ import annotations
import sys, wave
from pathlib import Path
import numpy as np

NAMES=["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"]

def read(p):
    import contextlib
    with wave.open(str(p)) as f:
        sr,ch,w=f.getframerate(),f.getnchannels(),f.getsampwidth()
        raw=f.readframes(f.getnframes())
    d=np.frombuffer(raw,dtype='<i2').astype(float)/32768.0
    if ch>1: d=d.reshape(-1,ch).mean(axis=1)
    return d,sr

def loudest(x,sr,sec=0.6):
    n=int(sr*sec)
    if len(x)<=n: return x
    # 用累积和求滑动能量，直接 np.convolve 在 4 秒 44.1k 上是 O(n*m)，太慢
    c=np.cumsum(np.concatenate(([0.0],x**2)))
    e=c[n:]-c[:-n]
    s=int(np.argmax(e))
    return x[s:s+n]

def estimate(x,sr,lo=60.,hi=800.):
    seg=loudest(x,sr)*np.hanning(int(sr*0.6))
    N=1<<16
    spec=np.abs(np.fft.rfft(seg,N)); fr=np.fft.rfftfreq(N,1/sr)
    def mag(f):
        i=int(round(f/(sr/N)))
        if i<1 or i>=len(spec): return 0.0
        return max(spec[max(0,i-2):i+3].max(),1e-12)
    cands=np.exp(np.linspace(np.log(lo),np.log(hi),1600))
    best=[]
    for f0 in cands:
        # 谐波数随基频下降，太低的不给额外加分
        nh=min(10,max(3,int(4000/f0)))
        s=sum(mag(f0*k)*(1.0/max(1,k)**0.6) for k in range(1,nh+1))
        best.append((s,f0))
    best.sort(reverse=True)
    return best[0][1],best[0][0]

def nm(f):
    m=69+12*np.log2(f/440.0); n=int(round(m))
    return NAMES[n%12]+str(n//12-1), m

if __name__=='__main__':
    for p in sorted(Path(sys.argv[1] if len(sys.argv)>1 else 'out/wav').glob('*.wav')):
        x,sr=read(p); f0,_=estimate(x,sr)
        name,m=nm(f0)
        print(f'{p.stem:>12} {f0:8.2f}Hz  MIDI {m:6.2f}  {name}')
