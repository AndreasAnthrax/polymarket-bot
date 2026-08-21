import Foundation

/// Wilson score bounds. The bot's `Wilson95↓` is the ONE-SIDED 95% lower bound (z = 1.6448536) —
/// `lowerBound(wins: 32, n: 32)` must reproduce the ledger's 0.9220. For a pure win streak the
/// closed form is n/(n+z²), which is what makes the countdown projection computable.
public enum Wilson {
    public static let oneSided95 = 1.6448536269514722
    public static let twoSided95 = 1.9599639845400545

    public static func lowerBound(wins: Int, n: Int, z: Double = oneSided95) -> Double {
        guard n > 0 else { return 0 }
        let p = Double(wins) / Double(n)
        let nn = Double(n)
        let denom = 1 + z * z / nn
        let center = (p + z * z / (2 * nn)) / denom
        let margin = z * ((p * (1 - p) / nn + z * z / (4 * nn * nn)).squareRoot()) / denom
        return center - margin
    }

    public static func upperBound(wins: Int, n: Int, z: Double = twoSided95) -> Double {
        1 - lowerBound(wins: n - wins, n: n, z: z)
    }

    /// Two-sided interval for chart error bars.
    public static func interval(wins: Int, n: Int, z: Double = twoSided95) -> ClosedRange<Double> {
        let lo = lowerBound(wins: wins, n: n, z: z)
        let hi = upperBound(wins: wins, n: n, z: z)
        return lo <= hi ? lo...hi : hi...lo
    }

    /// Smallest number of ADDITIONAL consecutive wins after which the one-sided lower bound
    /// clears `implied`. Nil if it can't happen within `cap` wins (e.g. after a loss lands).
    public static func winsToCross(wins: Int, n: Int, implied: Double,
                                   z: Double = oneSided95, cap: Int = 200) -> Int? {
        for m in 0...cap where lowerBound(wins: wins + m, n: n + m, z: z) > implied {
            return m
        }
        return nil
    }

    /// Lower bound after `k` more consecutive wins — powers the projection ticks on the gauge.
    public static func projectedLowerBound(wins: Int, n: Int, afterWins k: Int,
                                           z: Double = oneSided95) -> Double {
        lowerBound(wins: wins + k, n: n + k, z: z)
    }

    // MARK: - Multiplicity (mirrors trials.py)

    /// One-sided z for a Bonferroni family-wise error rate `alpha` spread across `N` DISTINCT
    /// hypothesis families. Port of `trials.py:deflated_z` — must stay numerically identical, since
    /// the bot's EDGE/NO_EDGE verdicts are computed there and merely displayed here.
    ///
    /// N is the count of distinct (lane, test_id) pairs — NOT the raw run count. Re-running the
    /// same hypothesis daily is repeated measurement of one hypothesis, so it does not inflate N.
    /// Grows slowly: N=1→1.645, N=10→2.576, N=40→3.023, N=200→3.481.
    public static func deflatedZ(N: Int, alpha: Double = 0.05) -> Double {
        let n = Swift.max(1, N)
        let a = Swift.min(Swift.max(alpha / Double(n), 1e-12), 0.5)
        return inverseNormalCDF(1 - a)
    }

    /// Wilson lower bound taken at the multiplicity-corrected confidence for `N` families.
    public static func lowerBoundDeflated(wins: Int, n: Int, N: Int, alpha: Double = 0.05) -> Double {
        Swift.max(0, lowerBound(wins: wins, n: n, z: deflatedZ(N: N, alpha: alpha)))
    }

    /// Acklam's inverse normal CDF. Rational approximation, |error| < 1.15e-9 over (0,1) — far
    /// tighter than any bound we display, and it keeps DeskModel dependency-free.
    static func inverseNormalCDF(_ p: Double) -> Double {
        guard p > 0, p < 1 else { return p <= 0 ? -.infinity : .infinity }
        let a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
                  1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
        let b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
                  6.680131188771972e+01, -1.328068155288572e+01]
        let c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
                 -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
        let d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
                 3.754408661907416e+00]
        let pLow = 0.02425, pHigh = 1 - pLow
        var q: Double, r: Double
        if p < pLow {
            q = (-2 * Foundation.log(p)).squareRoot()
            return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
                 / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
        } else if p <= pHigh {
            q = p - 0.5; r = q * q
            return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
                 / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
        } else {
            q = (-2 * Foundation.log(1 - p)).squareRoot()
            return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
                  / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
        }
    }
}
