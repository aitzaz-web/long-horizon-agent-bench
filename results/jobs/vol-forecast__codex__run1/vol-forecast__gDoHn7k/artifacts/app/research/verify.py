import os
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
os.environ['MKL_NUM_THREADS']='1'
import numpy as np,sys,time,importlib
sys.path.insert(0,'/app')
from evaluate import baseline
import forecaster
start=time.time();records=[]
for k in 'abcd':
 r=np.loadtxt('/app/data/series_'+k+'.csv',skiprows=1);n=int(.75*len(r));h=[];base=[];t0=time.time()
 for t in range(n,len(r)):
  v=forecaster.forecast(r[:t].copy());assert np.isfinite(v) and v>0;h.append(v)
 elapsed=time.time()-t0
 for t in range(n,len(r)):base.append(baseline(r[:t]))
 h=np.array(h);base=np.array(base);y=np.maximum(r[n:]**2,(.01*np.std(r[:n],ddof=1))**2)
 lc=y/h-np.log(y/h)-1;lb=y/base-np.log(y/base)-1
 imp=100*(lb.mean()-lc.mean())/lb.mean();records.append((lb,lc))
 np.savez('/app/research/check_'+k+'.npz',h=h,base=base,lc=lc,lb=lb)
 print(k,'improvement',round(imp,4),'forecast seconds',round(elapsed,2),'total seconds',round(time.time()-start,2),flush=True)
print('mean improvement',np.mean([100*(b.mean()-c.mean())/b.mean() for b,c in records]),flush=True)
# Block bootstrap, separate random blocks within each series.
rng=np.random.default_rng(123);boot=[]
for j in range(2000):
 vals=[]
 for b,c in records:
  starts=rng.integers(0,len(b),size=(len(b)+19)//20);idx=(starts[:,None]+np.arange(20))%len(b);idx=idx.ravel()[:len(b)]
  vals.append(100*(b[idx].mean()-c[idx].mean())/b[idx].mean())
 boot.append(np.mean(vals))
print('bootstrap95',np.percentile(boot,[2.5,97.5]),flush=True)
forecaster=importlib.reload(forecaster);t0=time.time()
for k in 'abcd':
 r=np.loadtxt('/app/data/series_'+k+'.csv',skiprows=1);n=int(.75*len(r));h=np.array([forecaster.forecast(r[:t].copy()) for t in range(n,len(r))]);old=np.load('/app/research/check_'+k+'.npz')['h']
 assert np.allclose(h,old,rtol=1e-9,atol=0), np.max(abs(h/old-1))
 print(k,'deterministic',np.max(abs(h/old-1)),flush=True)
print('second run seconds',time.time()-t0,flush=True)
