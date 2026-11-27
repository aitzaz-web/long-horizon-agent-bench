"""Markov switching conditional variance processes."""
import numpy as np
from scipy.special import logsumexp
from arch.univariate.volatility import GARCH


class MSGARCH(GARCH):
    """Haas parallel Markov switching GJR-GARCH process.

    Parameters
    ----------
    k : int
        Number of regimes.
    p : int
        Number of symmetric innovation lags.
    o : int
        Number of asymmetric innovation lags.
    q : int
        Number of variance lags.
    """
    def __init__(self, k=2, p=1, o=0, q=1):
        if any(not isinstance(v, (int, np.integer)) for v in (k,p,o,q)) or k < 1:
            raise ValueError('Orders and k must be integers, and k must be positive')
        super().__init__(p=p,o=o,q=q)
        self.k = k
        self._block = 1+p+o+q
        self._num_params = k*self._block+k*(k-1)
        self._name = 'MSGARCH'
        self._base = GARCH(p=p,o=o,q=q)

    def parameter_names(self):
        return [f'{n}.r{j}' for j in range(self.k) for n in self._base.parameter_names()] + [f'p.r{a}->r{b}' for a in range(self.k) for b in range(self.k-1)]

    def transition(self, parameters):
        """Construct the transition matrix from volatility parameters."""
        free = np.asarray(parameters)[self.k*self._block:].reshape(self.k,self.k-1)
        return np.column_stack((free,1-free.sum(axis=1)))

    def stationary(self, transition):
        """Compute stationary regime probabilities."""
        a = transition.T-np.eye(self.k)
        a[-1] = 1
        b = np.zeros(self.k); b[-1] = 1
        return np.linalg.lstsq(a,b,rcond=None)[0].clip(0,1)

    def bounds(self, resids):
        b = self._base.bounds(resids)
        b = [(max(0,l),u) for l,u in b]
        return b*self.k+[(0.,1.)]*(self.k*(self.k-1))

    def constraints(self):
        n=self.num_params
        rows=[r for r in np.eye(n)]; rhs=[0.]*n
        for j in range(self.k):
            r=np.zeros(n); r[j*self._block+1:(j+1)*self._block]=-1
            r[j*self._block+1+self.p:j*self._block+1+self.p+self.o]=-.5
            rows.append(r); rhs.append(-1.)
            if self.k>1:
                r=np.zeros(n); start=self.k*self._block+j*(self.k-1)
                r[start:start+self.k-1]=-1
                rows.append(r); rhs.append(-1.)
        return np.array(rows),np.array(rhs)

    def starting_values(self, resids):
        base=self._base.starting_values(resids)
        blocks=[]
        for j in range(self.k):
            v=base.copy(); v[0]*=np.exp((j-(self.k-1)/2)*1.5); blocks.extend(v)
        P=.05*np.ones((self.k,self.k))/self.k+.95*np.eye(self.k)
        return np.r_[blocks,P[:,:-1].ravel()]

    def compute_variance(self, parameters, resids, sigma2, backcast, var_bounds):
        self._regime_variances=np.column_stack([self._base.compute_variance(parameters[j*self._block:(j+1)*self._block],resids,np.empty(len(resids)),backcast,var_bounds) for j in range(self.k)])
        sigma2[:]=self._regime_variances@self.stationary(self.transition(parameters))
        return sigma2

    def filter(self, parameters, resids, sigma2, backcast, var_bounds, distribution, dp):
        """Evaluate the stable Hamilton filter and Kim smoother."""
        self.compute_variance(parameters,resids,sigma2,backcast,var_bounds)
        variances=self._regime_variances
        densities=np.column_stack([distribution.loglikelihood(dp,resids,variances[:,j],True) for j in range(self.k)])
        P=self.transition(parameters); prob=self.stationary(P)
        predicted=np.empty_like(variances); filtered=np.empty_like(variances); ll=np.empty(len(resids))
        for t in range(len(resids)):
            predicted[t]=prob
            sigma2[t]=prob@variances[t]
            weights=np.log(np.maximum(prob,1e-300))+densities[t]
            ll[t]=logsumexp(weights)
            filtered[t]=np.exp(weights-ll[t]); prob=filtered[t]@P
        smooth=filtered.copy()
        for t in range(len(resids)-2,-1,-1):
            smooth[t]=filtered[t]*(P@(smooth[t+1]/np.maximum(predicted[t+1],1e-300)))
            smooth[t]/=smooth[t].sum()
        self._filtered=filtered; self._smoothed=smooth
        return ll

    def ordered(self, parameters):
        """Return parameters in unconditional variance order."""
        blocks=np.asarray(parameters[:self.k*self._block]).reshape(self.k,self._block)
        weights=np.ones(self._block-1); weights[self.p:self.p+self.o]=.5
        persistence=blocks[:,1:]@weights
        unc=np.where(persistence<1,blocks[:,0]/np.maximum(1-persistence,1e-300),np.inf)
        order=np.lexsort((blocks[:,0],unc)); P=self.transition(parameters)
        return np.r_[blocks[order].ravel(),P[order][:,order][:,:-1].ravel()]
