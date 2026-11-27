"""Numerical operations for Markov switching volatility models."""

import numpy as np
from scipy.special import logsumexp


def _filter(logdens, transition, initial, return_log=False):
    n, k = logdens.shape
    predicted = np.empty((n, k))
    filtered = np.empty((n, k))
    logpred = np.empty((n, k))
    logfilt = np.empty((n, k))
    ll = np.empty(n)
    with np.errstate(divide="ignore"):
        logprob = np.log(initial)
        logtransition = np.log(transition)
    for t in range(n):
        logpred[t] = logprob
        predicted[t] = np.exp(logprob)
        joint = logprob + logdens[t]
        ll[t] = logsumexp(joint)
        logfilt[t] = joint - ll[t]
        filtered[t] = np.exp(logfilt[t])
        logprob = logsumexp(logfilt[t, :, None] + logtransition, axis=0)
    if return_log:
        return ll, predicted, filtered, logpred, logfilt
    return ll, predicted, filtered


def _smooth(filtered, predicted, transition, log_filtered=None, log_predicted=None):
    smoothed = filtered.copy()
    if log_filtered is not None:
        with np.errstate(divide="ignore"):
            logtransition = np.log(transition)
        logs = log_filtered.copy()
        for t in range(len(filtered) - 2, -1, -1):
            ratio = np.full(transition.shape[0], -np.inf)
            available = np.isfinite(log_predicted[t + 1])
            ratio[available] = logs[t + 1, available] - log_predicted[t + 1, available]
            logs[t] = log_filtered[t] + logsumexp(
                logtransition + ratio[None, :], axis=1
            )
            logs[t] -= logsumexp(logs[t])
            smoothed[t] = np.exp(logs[t])
        return smoothed
    for t in range(len(filtered) - 2, -1, -1):
        ratio = np.zeros(transition.shape[0])
        for j in range(len(ratio)):
            if predicted[t + 1, j] > 0:
                ratio[j] = smoothed[t + 1, j] / predicted[t + 1, j]
        smoothed[t] = filtered[t] * (transition @ ratio)
        smoothed[t] /= smoothed[t].sum()
    return smoothed


try:
    from arch.univariate.recursions import _ms_filter as _filter  # noqa: F401
    from arch.univariate.recursions import _ms_smooth as _smooth  # noqa: F401
except ImportError:
    pass
