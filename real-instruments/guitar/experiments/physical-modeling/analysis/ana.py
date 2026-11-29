import numpy as np, mido
from scipy.signal import butter, sosfiltfilt, hilbert
from scipy.io import wavfile

def load(p):
    fs,y=wavfile.read(p); y=y.astype(float)/32768
    if y.ndim>1: y=y.mean(axis=1)
    return fs,y

def midi_notes(path="../inputs/人鱼湾吉他谱.mid"):
    m=mido.MidiFile(path); t=0; act={}; notes=[]
    for msg in m:
        t+=msg.time
        if msg.type=="note_on" and msg.velocity>0: act.setdefault(msg.note,[]).append(t)
        elif msg.type in("note_off","note_on") and act.get(msg.note):
            s=act[msg.note].pop(0); notes.append((s,t-s,msg.note))
    return sorted(notes)

def band_env(y,fs,f0,rel=0.03,hop=64):
    lo,hi=f0*(1-rel),f0*(1+rel)
    sos=butter(4,[lo,hi],btype="band",fs=fs,output="sos")
    e=np.abs(hilbert(sosfiltfilt(sos,y)))
    # smooth ~8ms
    k=int(0.008*fs); e=np.convolve(e,np.ones(k)/k,mode="same")
    return e
midi=lambda n:440*2**((n-69)/12)
