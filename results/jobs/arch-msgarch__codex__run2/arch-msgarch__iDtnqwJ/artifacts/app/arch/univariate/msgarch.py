"""Markov switching parallel GARCH processes."""
import numpy as np
from scipy.special import logsumexp
from arch.univariate.volatility import GARCH


class MSGARCH(GARCH):
    """Haas Markov-switching GJR-GARCH volatility.

    Parameters
    ----------
    k : int
        Number of regimes.
    p : int
        Number of innovation lags.
    o : int
        Number of asymmetric innovation lags.
    q : int
        Number of variance lags.
    """
    def __init__(self, k=2, p=1, o=0, q=1):
        if isinstance(k, bool) or not isinstance(k, (int, np.integer)):
            raise TypeError('k must be an integer')
        if k < 1:
            raise ValueError('k must be at least 1')
        super().__init__(p, o, q)
        self._garch = GARCH(p, o, q)
        self.k = k
        self._block = 1+p+o+q
        self._num_params = k*self._block+k*(k-1)
        self._name = 'MSGARCH'

    def parameter_names(self):
        return [n+f'.r{j}' for j in range(self.k) for n in super(MSGARCH,self).parameter_names()]+[f'p.r{a}->r{b}' for a in range(self.k) for b in range(self.k-1)]

    def transition(self, parameters):
        """Return the row-stochastic transition matrix."""
        P = np.ones((self.k,self.k))
        if self.k > 1:
            P[:,:-1] = np.asarray(parameters)[self.k*self._block:].reshape(self.k,self.k-1)
            P[:,-1] = 1-P[:,:-1].sum(1)
        return P

    def stationary(self, P):
        """Return stationary regime weights."""
        a = np.vstack((P.T-np.eye(self.k),np.ones(self.k)))
        x = np.linalg.lstsq(a,np.r_[np.zeros(self.k),1.],rcond=None)[0]
        x = np.maximum(x,0)
        return x/x.sum()

    def bounds(self, resids):
        b = super().bounds(resids)
        b = [(max(0,l),u) for l,u in b]
        return b*self.k+[(0.,1.)]*(self.k*(self.k-1))

    def constraints(self):
        n = self.num_params
        a = np.eye(n).tolist(); b = [0.]*n
        for j in range(self.k):
            row = np.zeros(n); s=j*self._block
            row[s+1:s+self._block]=-1
            row[s+1+self.p:s+1+self.p+self.o]=-.5
            a.append(row); b.append(-1.)
            if self.k>1:
                row=np.zeros(n); s=self.k*self._block+j*(self.k-1)
                row[s:s+self.k-1]=-1
                a.append(row); b.append(-1.)
        return np.asarray(a),np.asarray(b)

    def starting_values(self,resids):
        base=self._garch.starting_values(resids)
        blocks=[]
        for scale in np.linspace(.25,1.75,self.k) if self.k>1 else [1.]:
            v=base.copy(); v[0]*=scale; blocks.extend(v)
        P=.95*np.eye(self.k)+.05*np.ones((self.k,self.k))/self.k
        return np.r_[blocks,P[:,:-1].ravel()]

    def compute_variance(self,parameters,resids,sigma2,backcast,var_bounds):
        v=np.empty((len(resids),self.k))
        for j in range(self.k):
            v[:,j] = self._garch.compute_variance(parameters[j*self._block:(j+1)*self._block],resids, np.ascontiguousarray(v[:,j]),backcast,var_bounds)
        self._regime_variances=v
        sigma2[:]=v@self.stationary(self.transition(parameters))
        return sigma2

    def filter(self,parameters,resids,sigma2,backcast,var_bounds,distribution,dp):
        """Evaluate stable forward probabilities and mixture likelihoods."""
        self.compute_variance(parameters,resids,sigma2,backcast,var_bounds)
        v=self._regime_variances
        logs=np.column_stack([distribution.loglikelihood(dp,resids,v[:,j],True) for j in range(self.k)])
        P=self.transition(parameters); prior=self.stationary(P)
        filtered=np.empty_like(v); predicted=np.empty_like(v); ll=np.empty(len(v))
        for t in range(len(v)):
            predicted[t]=prior
            z=np.log(np.maximum(prior,1e-300))+logs[t]
            ll[t]=logsumexp(z); filtered[t]=np.exp(z-ll[t])
            prior=filtered[t]@P
        sigma2[:]=(predicted*v).sum(1)
        smooth=filtered.copy()
        for t in range(len(v)-2,-1,-1):
            smooth[t]=filtered[t]*(P@(smooth[t+1]/np.maximum(predicted[t+1],1e-300)))
            smooth[t]/=smooth[t].sum()
        self._filtered=filtered; self._smoothed=smooth
        return ll

    def ordered(self,parameters):
        """Canonicalize regime labels by unconditional variance."""
        blocks=np.asarray(parameters[:self.k*self._block]).reshape(self.k,self._block)
        weights=np.ones(self._block-1); weights[self.p:self.p+self.o]=.5
        den=1-blocks[:,1:]@weights
        unc=np.divide(blocks[:,0],den,out=np.full(self.k,np.inf),where=den>0)
        order=np.lexsort((blocks[:,0],unc)); P=self.transition(parameters)[order][:,order]
        return np.r_[blocks[order].ravel(),P[:,:-1].ravel()]
