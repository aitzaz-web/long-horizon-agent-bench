import os,time,sys
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
os.environ['MKL_NUM_THREADS']='1'
t0=time.time();cpu=time.process_time()
import numpy as np
sys.path.insert(0,'/app')
import forecaster
k=sys.argv[1]
r=np.loadtxt('/app/data/series_'+k+'.csv',skiprows=1);n=int(.75*len(r))
h=np.array([forecaster.forecast(r[:t].copy()) for t in range(n,len(r))])
old=np.load('/app/research/check_'+k+'.npz')['h']
assert np.all(np.isfinite(h)) and np.all(h>0)
err=np.max(abs(h/old-1));assert err<1e-9,err
print(k,'fresh process: seconds',round(time.time()-t0,3),'CPU seconds',round(time.process_time()-cpu,3),'max relative difference',err,flush=True)
