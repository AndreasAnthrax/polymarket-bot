import Foundation
import DeskModel

/// Turns each JobSpec's evidence (runlog tail or output-file mtime) into a JobStatus,
/// schedule-aware: before the slot → expectedLater, after slot + grace with no run → overdue.
public struct OpsInspector: Sendable {
    public var root: URL
    public var graceMinutes: Int

    public init(root: URL, graceMinutes: Int = 45) {
        self.root = root
        self.graceMinutes = graceMinutes
    }

    public func health(specs: [JobSpec] = JobSpec.daily,
                       now: Date = .now,
                       calendar: Calendar = .current) -> [JobHealth] {
        specs.map { spec in
            JobHealth(id: spec.id, label: spec.label,
                      status: status(for: spec, now: now, calendar: calendar))
        }
    }

    func status(for spec: JobSpec, now: Date, calendar: Calendar) -> JobStatus {
        let todayString = BriefText.dateFormatter.string(from: now)
        let lastRunDate: String?
        let doneTime: String?

        switch spec.evidence {
        case .runlog(let name):
            let run = RunlogReader.lastRun(at: root.appendingPathComponent(name))
            lastRunDate = run?.dateString
            doneTime = run?.doneTime
        case .fileMtime(let name):
            let url = root.appendingPathComponent(name)
            guard let attrs = try? FileManager.default.attributesOfItem(atPath: url.path),
                  let mtime = attrs[.modificationDate] as? Date else {
                return .unknown
            }
            lastRunDate = BriefText.dateFormatter.string(from: mtime)
            doneTime = DateFormatter.localizedString(from: mtime, dateStyle: .none, timeStyle: .medium)
        }

        guard let lastRunDate else { return .unknown }

        if lastRunDate == todayString {
            return .ranToday(doneAt: doneTime ?? "running…")
        }

        guard let slot = spec.scheduledAt else {
            // Auxiliary job: report how far behind its last run is.
            if let last = BriefText.dateFormatter.date(from: lastRunDate) {
                let days = calendar.dateComponents([.day], from: last, to: now).day ?? 0
                return .staleDays(days)
            }
            return .unknown
        }

        let scheduled = String(format: "%02d:%02d", slot.hour, slot.minute)
        var slotComponents = calendar.dateComponents([.year, .month, .day], from: now)
        slotComponents.hour = slot.hour
        slotComponents.minute = slot.minute
        guard let slotDate = calendar.date(from: slotComponents) else { return .unknown }

        if now < slotDate.addingTimeInterval(TimeInterval(graceMinutes * 60)) {
            return .expectedLater(at: scheduled)
        }
        return .overdue(scheduled: scheduled)
    }
}
