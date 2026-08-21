import Foundation

/// How trustworthy a lane's data is right now, derived from header date / mtime / parse state.
public enum Freshness: Equatable, Sendable {
    case fresh
    case stale(days: Int)
    case missing
    case parseError(String)
}

/// Wrapper carrying a parsed value plus its file provenance. On a failed re-parse the previous
/// value is retained and `error` is set, so the UI never blanks while a job is mid-rewrite.
public struct Loaded<T: Sendable>: Sendable {
    public var value: T?
    public var modifiedAt: Date?
    public var headerDate: Date?
    public var error: String?

    public init(value: T? = nil, modifiedAt: Date? = nil, headerDate: Date? = nil, error: String? = nil) {
        self.value = value
        self.modifiedAt = modifiedAt
        self.headerDate = headerDate
        self.error = error
    }

    public static var empty: Loaded<T> { Loaded() }

    public func freshness(now: Date = .now, calendar: Calendar = .current) -> Freshness {
        if let error, value == nil { return .parseError(error) }
        guard value != nil else { return .missing }
        if let error { return .parseError(error) }
        let reference = headerDate ?? modifiedAt
        guard let reference else { return .fresh }
        let days = calendar.dateComponents([.day],
                                           from: calendar.startOfDay(for: reference),
                                           to: calendar.startOfDay(for: now)).day ?? 0
        return days <= 0 ? .fresh : .stale(days: days)
    }
}
