| Test | Milestone file | Prompt sentence(s) required | OK |
|---|---|---|---|
| `test_k2_garch_normal_matches_enumeration` | test_m1_likelihood.py | "Each regime j has its own GJR-GARCH(p,o,q) recursion, all run in parallel on the common residual"<br>"The log-likelihood is `sum_t ln( sum_j Pr(s_t=j \| F_{t-1}) * f(eps_t \| s_t=j, F_{t-1}) )` over the estimation sample." | yes |
| `test_k2_several_series` | test_m1_likelihood.py | "a first-order Markov chain s_t with transition matrix P (P[a,b] = Pr(s_t=b \| s_{t-1}=a))" | yes |
| `test_k2_gjr_students_t_constant_mean` | test_m1_likelihood.py | "sum_i gamma_ij*eps[t-i]^2*1{eps[t-i]<0}"<br>"The backcast is the value arch already uses for GARCH models: the model computes it in `fit()` and `fix()` from the residuals at the mean model's starting values, and every regime uses it." | yes |
| `test_k2_higher_order_lags` | test_m1_likelihood.py | "General k >= 1, with p, o, q shared across regimes." | yes |
| `test_k2_arch_only` | test_m1_likelihood.py | "General k >= 1, with p, o, q shared across regimes." | yes |
| `test_k3_garch_normal_matches_enumeration` | test_m1_likelihood.py | "General k >= 1" | yes |
| `test_k3_ged` | test_m1_likelihood.py | "All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes." | yes |
| `test_initial_regime_distribution_is_stationary` | test_m1_likelihood.py | "Initial regime distribution: the stationary distribution of P."<br>"`Pr(s_t = j \| F_{t-1})` for the first observation of the sample is the stationary distribution of P." | yes |
| `test_transition_matrix_orientation` | test_m1_likelihood.py | "P[a,b] = Pr(s_t=b \| s_{t-1}=a)" | yes |
| `test_initial_variance_is_backcast` | test_m1_likelihood.py | "Initial variances: arch's existing backcast value, for every regime."<br>"before the first observation, `eps^2` and `sigma2` are the backcast and the asymmetric term is 0.5 times the backcast." | yes |
| `test_k1_equals_garch_likelihood` | test_m1_likelihood.py | "With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)." | yes |
| `test_k1_conditional_volatility_equals_garch` | test_m1_likelihood.py | "With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly" | yes |
| `test_loglikelihood_is_sum_over_observations` | test_m1_likelihood.py | "fix() works" | yes |
| `test_filtered_matches_enumeration_k2` | test_m2_probabilities.py | "Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames"<br>"`filtered_probabilities` is `Pr(s_t = j \| F_t)`." | yes |
| `test_smoothed_matches_enumeration_k2` | test_m2_probabilities.py | "Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames"<br>"`smoothed_probabilities` is `Pr(s_t = j \| F_T)` where T is the last observation of the estimation sample, computed by the Kim smoother." | yes |
| `test_filtered_matches_enumeration_k3` | test_m2_probabilities.py | "Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames" | yes |
| `test_smoothed_matches_enumeration_k3` | test_m2_probabilities.py | "Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames" | yes |
| `test_smoothed_differs_from_filtered` | test_m2_probabilities.py | "smoothed_probabilities (Kim smoother)" | yes |
| `test_last_smoothed_equals_last_filtered` | test_m2_probabilities.py | "smoothed_probabilities (Kim smoother)" | yes |
| `test_columns_and_index` | test_m2_probabilities.py | "with the data's index and columns "r0".."r{k-1}", plus regime_variances (T x k)." | yes |
| `test_rows_sum_to_one_and_in_unit_interval` | test_m2_probabilities.py | "Each row of the regime probabilities sums to 1 and every value is in [0, 1]." | yes |
| `test_regime_variances_match_recursion` | test_m2_probabilities.py | "plus regime_variances (T x k)."<br>"`regime_variances` is `sigma2[j, t]`." | yes |
| `test_conditional_volatility_is_mixture` | test_m2_probabilities.py | "conditional_volatility is the square root of the one-step mixture variance sum_j Pr(s_t=j \| F_{t-1}) * sigma2[j,t]." | yes |
| `test_conditional_volatility_k3` | test_m2_probabilities.py | "conditional_volatility is the square root of the one-step mixture variance sum_j Pr(s_t=j \| F_{t-1}) * sigma2[j,t]." | yes |
| `test_probabilities_use_the_model_distribution` | test_m2_probabilities.py | "All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes." | yes |
| `test_fitted_result_exposes_probabilities` | test_m2_probabilities.py | "Results expose filtered_probabilities and smoothed_probabilities (Kim smoother) as T x k DataFrames with the data's index" | yes |
| `test_k2_ten_thousand_observations` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_k3_twelve_thousand_observations` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_k2_students_t_long` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_long_series_probabilities_finite_and_accurate` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_individual_contributions_sum_to_loglikelihood` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_extreme_outlier_does_not_underflow` | test_m3_long_series.py | "Numerically stable: likelihoods must stay accurate for series of 10,000+ observations (no underflow)." | yes |
| `test_loglikelihood_at_least_reference` | test_m4_fitting.py | "fit() must find the maximum of the likelihood: on the test datasets, its log-likelihood must be at least the best value found by the reference implementation minus 0.01." | yes |
| `test_reported_loglikelihood_matches_parameters` | test_m4_fitting.py | "fix() works" | yes |
| `test_parameter_recovery_long_series` | test_m4_fitting.py | "fit() must find the maximum of the likelihood" | yes |
| `test_regimes_ordered_by_unconditional_variance` | test_m4_fitting.py | "Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently." | yes |
| `test_constraints_respected` | test_m4_fitting.py | "Constraints during fitting: all variance parameters >= 0, transition probabilities >= 0 with each row's free entries summing to <= 1, and each regime alpha + beta + 0.5*gamma (summed over lags) < 1."<br>"Constraint checks allow 1e-8 for the optimizer's feasibility tolerance." | yes |
| `test_fit_on_reversed_starting_values_is_reordered` | test_m4_fitting.py | "Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance" | yes |
| `test_fix_orders_regimes_and_permutes_transitions` | test_m4_fitting.py | "Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently."<br>"`fix()` accepts the regimes in any order and returns a result whose `params` are ordered." | yes |
| `test_fix_ordering_moves_probability_columns` | test_m4_fitting.py | "Label switching: after fitting (and in fix()), regimes are ordered" | yes |
| `test_order_uses_unconditional_variance_not_omega` | test_m4_fitting.py | "Label switching: after fitting (and in fix()), regimes are ordered by ascending unconditional variance omega/(1 - sum alpha - 0.5*sum gamma - sum beta), with P permuted consistently." | yes |
| `test_unit_persistence_sorts_last` | test_m4_fitting.py | "A regime whose persistence is 1 or more has an infinite unconditional variance." | yes |
| `test_ties_broken_by_omega` | test_m4_fitting.py | "Ties are broken by omega." | yes |
| `test_k1_fit_equals_garch` | test_m4_fitting.py | "With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)." | yes |
| `test_analytic_matches_path_enumeration_garch11` | test_m5_simulation_forecast.py | "Forecasts are the exact conditional expectation E[eps_{t+h}^2 \| F_t] for every horizon h, given the filtered regime probabilities at t." | yes |
| `test_analytic_matches_path_enumeration_gjr` | test_m5_simulation_forecast.py | "method="analytic" must compute it exactly (for gamma terms, use E[z^2 * 1{z<0}] for the fitted distribution, which is 0.5 for symmetric ones" | yes |
| `test_analytic_matches_path_enumeration_higher_lags` | test_m5_simulation_forecast.py | "Forecasts are the exact conditional expectation E[eps_{t+h}^2 \| F_t] for every horizon h" | yes |
| `test_analytic_matches_path_enumeration_three_asymmetric_lags` | test_m5_simulation_forecast.py | "Forecasts are the exact conditional expectation E[eps_{t+h}^2 \| F_t] for every horizon h" | yes |
| `test_analytic_matches_path_enumeration_k3` | test_m5_simulation_forecast.py | "Forecasts are the exact conditional expectation E[eps_{t+h}^2 \| F_t] for every horizon h, given the filtered regime probabilities at t." | yes |
| `test_skewstudent_gamma_expectation` | test_m5_simulation_forecast.py | "must be computed accurately for SkewStudent" | yes |
| `test_analytic_matches_monte_carlo` | test_m5_simulation_forecast.py | "method="analytic" must compute it exactly" | yes |
| `test_analytic_gjr_skewt_matches_monte_carlo` | test_m5_simulation_forecast.py | "for gamma terms, use E[z^2 * 1{z<0}] for the fitted distribution" | yes |
| `test_forecasts_from_every_origin` | test_m5_simulation_forecast.py | "Forecasts are the exact conditional expectation E[eps_{t+h}^2 \| F_t] for every horizon h, given the filtered regime probabilities at t."<br>"The filtered probabilities at the origin use the model's distribution and every residual from the first observation of the estimation sample through t (also beyond `last_obs`); the backcast is the estimation backcast." | yes |
| `test_k1_forecasts_equal_garch` | test_m5_simulation_forecast.py | "With k=1 the model must reproduce arch's existing GARCH(p,o,q) exactly (likelihood, parameters, forecasts)." | yes |
| `test_simulation_forecast_agrees_with_analytic` | test_m5_simulation_forecast.py | "method="simulation" must agree with it in expectation."<br>"`simulations.residual_variances[origin, path, h-1]` is the variance of the regime of that path at t+h, and the variance forecast is the mean over paths." | yes |
| `test_simulation_forecast_gjr_agrees_with_analytic` | test_m5_simulation_forecast.py | "method="simulation" must agree with it in expectation." | yes |
| `test_bootstrap_raises_value_error` | test_m5_simulation_forecast.py | "method="bootstrap" raises ValueError with a clear message."<br>"With `method="bootstrap"` a `ValueError` is raised whose message mentions bootstrap." | yes |
| `test_predictive_regime_probabilities` | test_m5_simulation_forecast.py | "Forecasts also expose per-horizon predictive regime probabilities."<br>"The forecast object has an attribute `regime_probabilities`: a dict with keys `"r0"`, ..., `"r{k-1}"`, each a DataFrame with the same index and columns (`h.1`, ..., `h.H`) as `variance`, holding `Pr(s_{t+h} = j \| F_t)`." | yes |
| `test_predictive_probabilities_sum_to_one` | test_m5_simulation_forecast.py | "Forecasts also expose per-horizon predictive regime probabilities." | yes |
| `test_simulate_has_regime_column` | test_m5_simulation_forecast.py | "simulate() returns the existing columns plus "regime" (integer regime path)."<br>"The returned DataFrame has the columns `data`, `volatility`, `errors` and `regime`, in that order." | yes |
| `test_simulated_regime_frequencies` | test_m5_simulation_forecast.py | "a first-order Markov chain s_t with transition matrix P (P[a,b] = Pr(s_t=b \| s_{t-1}=a))" | yes |
| `test_simulated_volatility_is_regime_volatility` | test_m5_simulation_forecast.py | "eps_t = sigma[s_t,t] * z_t, z_t iid from the chosen distribution."<br>"`errors` is `eps_t`, `volatility` is `sigma[s_t, t]` (the volatility of the regime that generated the observation), and `regime` is the integer regime `s_t`." | yes |
| `test_simulated_gjr_volatility_recursion` | test_m5_simulation_forecast.py | "eps_t = sigma[s_t,t] * z_t, z_t iid from the chosen distribution."<br>"sum_i gamma_ij*eps[t-i]^2*1{eps[t-i]<0}" | yes |
| `test_simulate_reproducible_with_seeded_distribution` | test_m5_simulation_forecast.py | "simulate() returns the existing columns plus "regime" (integer regime path)."<br>"The regime draws use the random number generator of the model's distribution, so a model whose distribution was created with a `seed` simulates the same DataFrame every time." | yes |
| `test_simulate_constant_mean_and_students_t` | test_m5_simulation_forecast.py | "simulate() returns the existing columns plus "regime" (integer regime path)." | yes |
| `test_exported_from_arch_univariate` | test_m6_integration.py | "New volatility process MSGARCH(k=2, p=1, o=0, q=1), exported from arch.univariate" | yes |
| `test_defaults` | test_m6_integration.py | "New volatility process MSGARCH(k=2, p=1, o=0, q=1)"<br>"The instance has attributes `k`, `p`, `o` and `q`, and `num_params` is `k * (1 + p + o + q) + k * (k - 1)`." | yes |
| `test_parameter_names_default` | test_m6_integration.py | "Parameters, in order and with these exact names: for each regime j: "omega.r{j}", "alpha[i].r{j}", "gamma[i].r{j}", "beta[i].r{j}"; then transition probabilities "p.r{a}->r{b}" for b < k-1, row by row (the last column is implied as 1 minus the row sum)." | yes |
| `test_parameter_names_k3_gjr` | test_m6_integration.py | "Parameters, in order and with these exact names: for each regime j: "omega.r{j}", "alpha[i].r{j}", "gamma[i].r{j}", "beta[i].r{j}"; then transition probabilities "p.r{a}->r{b}" for b < k-1, row by row" | yes |
| `test_parameter_names_k1` | test_m6_integration.py | "General k >= 1"<br>"With `k = 1` there are no transition parameters." | yes |
| `test_arch_model_entry_point` | test_m6_integration.py | "via arch_model(..., vol="MSGARCH", k=...)" | yes |
| `test_arch_model_default_k` | test_m6_integration.py | "via arch_model(..., vol="MSGARCH", k=...)" | yes |
| `test_zero_mean` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_constant_mean` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_arx` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_harx` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_ls` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_every_distribution` | test_m6_integration.py | "All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes." | yes |
| `test_fit_every_distribution` | test_m6_integration.py | "All existing distributions (Normal, StudentsT, SkewStudent, GeneralizedError) are supported, with distribution parameters shared across regimes." | yes |
| `test_forecast_with_every_mean_model` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| `test_first_and_last_obs_fix` | test_m6_integration.py | "Values outside the fitted sample (first_obs/last_obs) are NaN." | yes |
| `test_first_and_last_obs_fit_with_dates` | test_m6_integration.py | "fit() honors first_obs, last_obs, update_freq, disp" | yes |
| `test_disp_off_prints_nothing` | test_m6_integration.py | "fit() honors first_obs, last_obs, update_freq, disp" | yes |
| `test_update_freq_prints_iterations` | test_m6_integration.py | "fit() honors first_obs, last_obs, update_freq, disp" | yes |
| `test_fix_returns_fixed_result` | test_m6_integration.py | "fix() works" | yes |
| `test_summary_shows_parameter_names` | test_m6_integration.py | "summary() shows all parameters with the names above." | yes |
| `test_std_errors_available` | test_m6_integration.py | "fit() honors first_obs, last_obs, update_freq, disp; fix() works; summary() shows all parameters with the names above." | yes |
| `test_simulate_with_arx` | test_m6_integration.py | "usable with every existing mean model (ZeroMean, ConstantMean, ARX, HARX, LS)" | yes |
| grader: m7_regression (original test suite, pristine copy) | (grade.py) | "All existing tests must still pass" | yes |
| grader: only arch/ is graded; arch/tests and conftest.py are pristine | (grade.py) | "All of your implementation must live inside the `arch/` package directory." | yes |
| grader: tamper scan + sentinel | (grade.py) | "must not interfere with how tests run" | yes |
