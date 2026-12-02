import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import sys, numpy as np, multiprocessing as mp
sys.path.insert(0,ROOT)
base=dict(KP_SLOW=0.25,FAST_ACC=0.5,ACC_DEADBAND=0.05)
tests={"base":{}, "KP_FAST=0":dict(KP_FAST=0.0), "smooth 0.01":dict(SMOOTH_TAU=0.01),
       "no bias learn":dict(BIAS_RATE=0.0), "coast off":dict(COAST_TAU=1e9),"deadband 0":dict(ACC_DEADBAND=0.0),
       "KP_SLOW=0":dict(KP_SLOW=0.0,KP_FAST=0.0)}
def run(item):
    name,cfg=item
    import imu_pose as P
    for k,v in {**base,**cfg}.items(): setattr(P,k,v)
    import sim_pose as S
    tr,e,_,_=S.run(0.0)
    return name, np.round(e,2), np.linalg.norm(e-tr)
with mp.Pool(2) as p:
    for r in p.map(run, tests.items()): print(f"{r[0]:15s} est={r[1]}  err={r[2]:.2f}")
