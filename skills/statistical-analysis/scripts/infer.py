"""Continuous outcomes. All effects follow the stated level order."""

from itertools import combinations
import numpy as np
from scipy import stats as st


def describe(x):
    if not len(x):
        return {"n": 0}
    q = np.percentile(x, [0, 25, 50, 75, 100])
    sd = np.std(x, ddof=1) if len(x) > 1 else None
    p = st.shapiro(x).pvalue if sd and 3 <= len(x) <= 5000 else None
    return dict(
        n=len(x),
        mean=np.mean(x),
        sd=sd,
        min=q[0],
        q1=q[1],
        median=q[2],
        q3=q[3],
        max=q[4],
        skew=st.skew(x, bias=False) if sd and len(x) > 2 else None,
        shapiro_p=p,
    )


def contrast(a, b, mode, method):
    paired = mode == "paired"
    corr = mode == "association"
    n, m = len(a), len(b)
    if min(n, m) < (4 if corr else 2):
        raise ValueError("有效样本不足")
    samples = [b - a] if paired else [a, b]
    if any(np.ptp(x) == 0 for x in samples):
        raise ValueError("组、差值或变量为常数，暂停推断")
    diag = [describe(x) for x in samples]
    doubt = any(
        d["n"] < 5
        or (d["shapiro_p"] is not None and d["shapiro_p"] < 0.05 and d["n"] < 30)
        for d in diag
    )
    if method == "auto":
        method = "rank" if doubt else "parametric"
    if method not in ("parametric", "rank"):
        raise ValueError("未知方法")
    if method == "rank":
        rng = np.random.default_rng(1729)
        if corr:

            def effect(x, y):
                return st.spearmanr(x, y).statistic

            name = "Spearman rho"
            r = effect(a, b)
            if min(n, m) < 5:
                raise ValueError("秩相关样本不足，保留描述")
            # Permute ranks once per replicate, preserving ties.
            u, v = [st.rankdata(x) - (n + 1) / 2 for x in (a, b)]
            observed = abs(u @ v)
            p = (
                1 + sum(abs(u @ rng.permutation(v)) >= observed for _ in range(9999))
            ) / 10000
            statistic = r
        elif paired:
            name = "sign / median(B-A)"

            def effect(x, y):
                return np.median(y - x)

            nz = (b != a).sum()
            statistic = int((b > a).sum())
            p = st.binomtest(statistic, int(nz)).pvalue
        else:
            name = "Mann-Whitney U(B,A) / P(B>A)+0.5P(tie)"

            def effect(x, y):
                t = np.sort(x)
                return np.mean(
                    np.searchsorted(t, y) + np.searchsorted(t, y, side="right")
                ) / (2 * len(x))

            ties = len(np.unique(np.r_[a, b])) < n + m
            how = "exact" if min(n, m) <= 8 and not ties else "asymptotic"
            if ties and min(n, m) < 10:
                how = st.PermutationMethod(n_resamples=9999, random_state=1729)
            statistic, p = st.mannwhitneyu(b, a, method=how)
        boot = []
        for _ in range(2000):
            i = rng.integers(n, size=n)
            j = i if paired or corr else rng.integers(m, size=m)
            if corr and (np.ptp(a[i]) == 0 or np.ptp(b[j]) == 0):
                continue
            boot.append(effect(a[i], b[j]))
        if len(boot) < 1800:
            raise ValueError("重抽退化过多")
        ci = np.percentile(boot, [2.5, 97.5]).tolist()
        label = "percentile bootstrap (exploratory)"
        if paired:
            # Invert the binomial tails for an order-statistic median interval.
            d = np.sort(b - a)
            valid = [k for k in range(n // 2) if st.binom.cdf(k, n, 0.5) <= 0.025]
            ci = [d[max(valid)], d[-max(valid) - 1]] if valid else [None, None]
            label = "distribution-free median (unbounded if null endpoints)"
        elif not corr and (min(n, m) < 10 or ci[0] == ci[1]):
            radius = np.sqrt(0.5 * (1 / n + 1 / m) * np.log(40))
            ci = [max(0, effect(a, b) - radius), min(1, effect(a, b) + radius)]
            label = "bounded differences, conservative"
        elif corr and ci[0] == ci[1]:
            ci = [-1, 1]
            label = "uninformative range due to degenerate bootstrap"
        return dict(
            test=name,
            statistic=statistic,
            df=None,
            p=p,
            effect=effect(a, b),
            ci95=ci,
            ci_method=label,
            valid_draws=len(boot),
            null=0.5 if not paired and not corr else 0,
        )
    if corr:
        r = float(np.corrcoef(a, b)[0, 1])
        if abs(r) >= 1 - 1e-14:
            raise ValueError("近完全线性，核实重复列或派生关系")
        df = n - 2
        t = r * np.sqrt(df / (1 - r * r))
        ci = np.tanh(
            np.arctanh(r) + np.array([-1, 1]) * st.norm.ppf(0.975) / np.sqrt(n - 3)
        )
        name = "Pearson r"
        delta = r
        label = "Fisher z"
    else:
        delta = np.mean(b - a) if paired else np.mean(b) - np.mean(a)
        if paired:
            df = n - 1
            se = np.std(b - a, ddof=1) / np.sqrt(n)
            name = "paired t / mean(B-A)"
        else:
            x, y = np.var(a, ddof=1) / n, np.var(b, ddof=1) / m
            df = (x + y) ** 2 / (x * x / (n - 1) + y * y / (m - 1))
            se = np.sqrt(x + y)
            name = "Welch t / mean(B)-mean(A)"
        t = delta / se
        ci = delta + np.array([-1, 1]) * st.t.ppf(0.975, df) * se
        label = "Student t"
    return dict(
        test=name,
        statistic=t,
        df=df,
        p=2 * st.t.sf(abs(t), df),
        effect=delta,
        ci95=ci.tolist(),
        ci_method=label,
        null=0,
    )


def analyze(groups, mode, method):
    values = list(groups.values())
    out = dict(
        descriptive={k: describe(x) for k, x in groups.items()},
        contrasts=[],
        warnings=[],
    )
    if mode == "paired":
        out["difference"] = describe(values[1] - values[0])
    if (
        mode == "independent"
        and min(map(len, values)) >= 3
        and all(np.ptp(x) > 0 for x in values)
    ):
        z = [abs(x - np.median(x)) for x in values]
        if any(np.ptp(x) > 0 for x in z):
            out["brown_forsythe_p"] = st.levene(*values, center="median").pvalue
    if mode == "describe":
        return out
    if len(values) > 2:
        if min(map(len, values)) >= 2 and all(np.ptp(x) > 0 for x in values):
            n = np.array(list(map(len, values)))
            k = len(n)
            if method == "parametric" or (method == "auto" and min(n) >= 30):
                w = n / np.array([np.var(x, ddof=1) for x in values])
                means = np.array(list(map(np.mean, values)))
                term = sum((1 - w / w.sum()) ** 2 / (n - 1)) / (k * k - 1)
                f = (
                    sum(w * (means - np.average(means, weights=w)) ** 2)
                    / (k - 1)
                    / (1 + 2 * (k - 2) * term)
                )
                out["global"] = dict(
                    test="Welch ANOVA",
                    statistic=f,
                    df=[k - 1, 1 / (3 * term)],
                    p=st.f.sf(f, k - 1, 1 / (3 * term)),
                )
            else:
                h, p = st.kruskal(*values)
                out["global"] = dict(
                    test="Kruskal-Wallis",
                    statistic=h,
                    df=k - 1,
                    p=p,
                    epsilon2=(h - k + 1) / (sum(n) - k) if sum(n) > k else None,
                )
                if min(n) < 5:
                    out["warnings"].append("小组 n<5，H 渐近近似不稳")
            if method == "auto":
                method = "parametric" if min(n) >= 30 else "rank"
        else:
            out["warnings"].append("常数组或样本不足，未作总体检验")
    for a, b in combinations(groups, 2):
        try:
            r = contrast(groups[a], groups[b], mode, method)
            r.update(A=a, B=b)
            out["contrasts"].append(r)
        except ValueError as e:
            out["warnings"].append(f"{a} / {b}: {e}")
    count = len(values) * (len(values) - 1) // 2
    adj = 0
    for i, r in enumerate(sorted(out["contrasts"], key=lambda r: r["p"])):
        adj = max(adj, min(1, (count - i) * r["p"]))
        r["holm_p"] = adj
    return out
