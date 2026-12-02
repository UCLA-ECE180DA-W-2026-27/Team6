import os as _os, sys as _sys
HERE = _os.path.dirname(_os.path.abspath(__file__))
ROOT = _os.path.dirname(HERE)
_sys.path.insert(0, ROOT); _sys.path.insert(0, HERE)
import sys, itertools, numpy as np, multiprocessing as mp
sys.path.insert(0,ROOT)
def run(cfg):
    import imu_pose as P, importlib
    for k,v in cfg.items(): setattr(P,k,v)
    import sim_hand as H, sim_pose as S
    moves=[(5,1.5,np.array([.6,0,0])),(12,1.5,np.array([0,.5,0])),(20,1.5,np.array([-.3,0,.3]))]
    _,e1,m1=H.simulate(60)
    tr2,e2,_=H.simulate(30,moves=moves,seed=3)
    _,e3,m3=H.simulate(60,tremor_deg=1.5,jitter=0.004,seed=5)
    tr4,e4,_,_=S.run(0.0)
    return cfg, m1, np.linalg.norm(e2-tr2), m3, np.linalg.norm(e4-tr4), e2, e4
grid=[dict(MAX_MOVE_S=m) for m in [4.0,6.0]]
with mp.Pool(min(8,mp.cpu_count())) as pool:
    res=pool.map(run,grid)
res.sort(key=lambda r: r[1]+r[2]+0.3*r[3]+r[4])
for cfg,m1,e2,m3,e4,v2,v4 in res[:10]:
    print({k:(v if v<1e8 else 'off') for k,v in cfg.items()}, f"still60s_max={m1:.2f}  moves_err={e2:.2f}  harsh_max={m3:.1f}  ideal_err={e4:.2f}", np.round(v2,2), np.round(v4,2))
