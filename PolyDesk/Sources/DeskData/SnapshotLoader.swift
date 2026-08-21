import Foundation
import DeskModel

/// Assembles a full DeskSnapshot in one pass (~15 small files + sqlite, <50ms). Per-file parse
/// failures keep the previous snapshot's value and surface `.parseError` — the UI never blanks
/// while a launchd job is mid-rewrite. `@concurrent` guarantees off-main execution under
/// Swift 6.2 semantics regardless of the caller's isolation.
public struct SnapshotLoader: Sendable {
    public let reader: LocalFileReader
    public let root: URL

    public init(root: URL) {
        self.root = root
        self.reader = LocalFileReader(root: root)
    }

    @concurrent
    public func load(previous: DeskSnapshot) async -> DeskSnapshot {
        var snapshot = previous

        snapshot.edge = brief(EdgeParser.self, previous: previous.edge)
        // Merge in the state file's read (authoritative for transitions) when present.
        if case let stateResult = file("no_carry_edge_state.json"),
           let data = stateResult.data,
           let state = try? JSONDecoder().decode(EdgeStateFile.self, from: data),
           var edge = snapshot.edge.value {
            edge.read = state.last_read
            snapshot.edge.value = edge
        }

        snapshot.digest = brief(DigestParser.self, previous: previous.digest)
        snapshot.scoreboardText = brief(ScoreboardTextParser.self, previous: previous.scoreboardText)
        snapshot.analyst = brief(AnalystParser.self, previous: previous.analyst)
        snapshot.winQuality = brief(WinQualityParser.self, previous: previous.winQuality)
        snapshot.strategyBrief = brief(StrategyBriefParser.self, previous: previous.strategyBrief)
        snapshot.paperLab = decodable(PaperLabSnapshot.self, "paper_lab_summary.json",
                                      previous: previous.paperLab)
        snapshot.dayTrading = decodable(DayTradingSnapshot.self, "day_trade_summary.json",
                                        previous: previous.dayTrading)
        snapshot.dayBacktest = decodable(DayBacktestSnapshot.self, "day_trade_backtest.json",
                                         previous: previous.dayBacktest)
        snapshot.radarBridge = decodable(RadarBridgeSnapshot.self, "radar_bridge_snapshot.json",
                                         previous: previous.radarBridge)
        snapshot.reflexTrendPulse = externalDecodable(
            ReflexTrendPulseSnapshot.self,
            FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent(".openclaw/radar/state/trend_pulse/latest.json"),
            label: "REFLEX trend pulse",
            previous: previous.reflexTrendPulse
        )
        snapshot.decisionLayer = decodable(DecisionLayer.self, "daily_decision_layer.json",
                                           previous: previous.decisionLayer)
        snapshot.pmxtReadonly = decodable(PMXTReadOnlySnapshot.self, "pmxt_readonly_snapshot.json",
                                          previous: previous.pmxtReadonly)
        snapshot.worldIntel = decodable(WorldIntelSnapshot.self, "world_intel_snapshot.json",
                                        previous: previous.worldIntel)
        snapshot.resolutionCalendar = decodable(ResolutionCalendar.self, "resolution_calendar.json",
                                                previous: previous.resolutionCalendar)
        snapshot.reflexHealth = decodable(ReflexHealth.self, "reflex_health.json",
                                          previous: previous.reflexHealth)

        snapshot.scoreboardHistory = jsonl(ScoreboardSnapshot.self, "scoreboard.jsonl",
                                           previous: previous.scoreboardHistory)
        snapshot.decisions = jsonl(StrategyDecision.self, "strategy_v2_decisions.jsonl",
                                   previous: previous.decisions)
        snapshot.explore = jsonl(ExploreTrade.self, "strategy_v2_explore.jsonl",
                                 previous: previous.explore)
        snapshot.noCarry = jsonl(NoCarryPosition.self, "no_carry_ledger.jsonl",
                                 previous: previous.noCarry)
        snapshot.calibration = jsonl(CalibrationRow.self, "calibration_ledger.jsonl",
                                     previous: previous.calibration)
        snapshot.brier = jsonl(BrierRow.self, "brier_ledger.jsonl", previous: previous.brier)

        snapshot.trials = trialsReport(previous: previous.trials)
        snapshot.cronJobs = cronJobs(previous: previous.cronJobs)
        snapshot.artifactTimes = artifactTimes()
        snapshot.tripwires = tripwires()
        snapshot.miniBriefs = miniBriefs()
        snapshot.lessons = rawText("lessons.md", previous: previous.lessons)
        snapshot.arbBlacklistCount = arbBlacklistCount()
        snapshot.ops = OpsInspector(root: root).health()
        if let cb = CentralBankReader().read() {
            snapshot.centralBanks = Loaded(value: cb, modifiedAt: .now, headerDate: nil, error: nil)
        } else {
            var kept = previous.centralBanks
            kept.error = "macro reflex snapshots dir not found"
            snapshot.centralBanks = kept
        }
        snapshot.loadedAt = .now
        return snapshot
    }

    // MARK: - Building blocks

    private func file(_ name: String) -> (data: Data?, mtime: Date?, error: String?) {
        // Two retries with a 150ms pause: a truncate-and-rewrite window is milliseconds wide.
        for attempt in 0..<3 {
            do {
                let (data, mtime) = try reader.read(name)
                if !data.isEmpty { return (data, mtime, nil) }
            } catch {
                return (nil, nil, "\(error)")
            }
            if attempt < 2 { usleep(150_000) }
        }
        return (nil, nil, "empty after retries: \(name)")
    }

    private func brief<P: BriefParser>(_ parser: P.Type, previous: Loaded<P.Output>) -> Loaded<P.Output> {
        let result = file(P.fileName)
        guard let data = result.data, let text = String(data: data, encoding: .utf8) else {
            var kept = previous
            kept.error = result.error ?? "unreadable \(P.fileName)"
            return kept
        }
        do {
            let value = try P.parse(text)
            return Loaded(value: value, modifiedAt: result.mtime,
                          headerDate: BriefText.headerDate(in: text), error: nil)
        } catch {
            var kept = previous
            kept.error = "\(error)"
            return kept
        }
    }

    private func jsonl<T: Decodable & Sendable>(_ type: T.Type, _ name: String,
                                                previous: Loaded<[T]>) -> Loaded<[T]> {
        let result = file(name)
        guard let data = result.data else {
            var kept = previous
            kept.error = result.error
            return kept
        }
        let (rows, skipped) = JSONL.decode(T.self, from: data)
        guard !rows.isEmpty else {
            var kept = previous
            kept.error = "no decodable rows in \(name)"
            return kept
        }
        return Loaded(value: rows, modifiedAt: result.mtime, headerDate: nil,
                      error: skipped > 0 ? "\(skipped) unparsed line(s) skipped" : nil)
    }

    private func decodable<T: Decodable & Sendable>(_ type: T.Type, _ name: String,
                                                    previous: Loaded<T>) -> Loaded<T> {
        let result = file(name)
        guard let data = result.data else {
            var kept = previous
            kept.error = result.error
            return kept
        }
        do {
            let value = try JSONDecoder().decode(T.self, from: data)
            return Loaded(value: value, modifiedAt: result.mtime, headerDate: nil, error: nil)
        } catch {
            var kept = previous
            kept.error = "\(error)"
            return kept
        }
    }

    private func externalDecodable<T: Decodable & Sendable>(_ type: T.Type, _ url: URL,
                                                            label: String,
                                                            previous: Loaded<T>) -> Loaded<T> {
        do {
            let data = try Data(contentsOf: url)
            let value = try JSONDecoder().decode(T.self, from: data)
            let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
            return Loaded(value: value, modifiedAt: attrs?[.modificationDate] as? Date,
                          headerDate: nil, error: nil)
        } catch {
            var kept = previous
            kept.error = "\(label): \(error.localizedDescription)"
            return kept
        }
    }

    private func rawText(_ name: String, previous: Loaded<String>) -> Loaded<String> {
        let result = file(name)
        guard let data = result.data, let text = String(data: data, encoding: .utf8) else {
            var kept = previous
            kept.error = result.error
            return kept
        }
        return Loaded(value: text, modifiedAt: result.mtime,
                      headerDate: BriefText.headerDate(in: text), error: nil)
    }

    private func trialsReport(previous: Loaded<TrialsReport>) -> Loaded<TrialsReport> {
        let url = root.appendingPathComponent("trials.db")
        guard FileManager.default.fileExists(atPath: url.path) else {
            return Loaded(error: "missing: trials.db")
        }
        do {
            let report = try TrialsDB.read(at: url)
            let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
            return Loaded(value: report, modifiedAt: attrs?[.modificationDate] as? Date,
                          headerDate: nil, error: nil)
        } catch {
            var kept = previous
            kept.error = "\(error)"       // SQLITE_BUSY path: reuse last-good report
            return kept
        }
    }

    /// The OpenClaw gateway's cron fleet — the desk's SECOND scheduler. Lives outside the bot
    /// directory and belongs to another app, so every failure mode degrades to "no cron data"
    /// rather than surfacing as a desk problem.
    private func cronJobs(previous: Loaded<[CronJobHealth]>) -> Loaded<[CronJobHealth]> {
        let url = OpenClawCronDB.defaultURL()
        do {
            let jobs = try OpenClawCronDB.read(at: url)
            let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
            return Loaded(value: jobs, modifiedAt: attrs?[.modificationDate] as? Date,
                          headerDate: nil, error: nil)
        } catch {
            var kept = previous
            kept.error = "\(error)"       // busy writer / gateway upgrade: reuse last-good list
            return kept
        }
    }

    /// mtimes for every file a gateway cron claims to produce. Cheap: a handful of stats.
    /// A missing file is simply absent from the map — CronArtifact reports that as
    /// `.artifactMissing` rather than silently treating it as fresh.
    private func artifactTimes() -> [String: Date] {
        var out: [String: Date] = [:]
        for (_, name) in CronArtifact.mapping {
            let url = root.appendingPathComponent(name)
            if let attrs = try? FileManager.default.attributesOfItem(atPath: url.path),
               let mtime = attrs[.modificationDate] as? Date {
                out[name] = mtime
            }
        }
        return out
    }

    private func tripwires() -> [Tripwire] {
        var wires: [Tripwire] = []
        if let data = file("crypto_taker_tripwire.txt").data,
           let text = String(data: data, encoding: .utf8),
           let wire = try? TripwireParser.parse(id: "crypto_taker", name: "BTC-taker", text: text) {
            wires.append(wire)
        }
        if let data = file("no_carry_edge.txt").data,
           let text = String(data: data, encoding: .utf8),
           let wire = try? TripwireParser.parse(id: "no_carry_edge", name: "NO-carry edge", text: text) {
            wires.append(wire)
        }
        return wires
    }

    private func miniBriefs() -> [MiniBrief] {
        let sources: [(id: String, title: String, file: String)] = [
            ("scan", "Morning scan", "scan_summary.txt"),
            ("patterns", "Pattern report", "patterns_brief.txt"),
            ("lp", "LP rewards", "lp_brief.txt"),
            ("movers", "Movers", "news_brief.txt"),
            ("divergence", "Forecast divergence", "forecast_divergence.txt"),
            ("weather", "Weather edge", "weather_brief.txt"),
            ("smart_money", "Copy-trade (weekly)", "smart_money_brief.txt"),
            ("cb_docs", "CB doc analyst", "cb_doc_brief.txt"),
            ("cb_patterns", "CB/powers patterns", "cb_patterns_brief.txt"),
        ]
        return sources.compactMap { source in
            guard let data = file(source.file).data,
                  let text = String(data: data, encoding: .utf8) else { return nil }
            if source.id == "patterns" || source.id == "smart_money" {
                return ResultBrief.miniBrief(id: source.id, title: source.title, text: text)
            }
            return MiniBriefParser.parse(id: source.id, title: source.title, text: text)
        }
    }

    private func arbBlacklistCount() -> Int? {
        guard let data = file("arb_blacklist.json").data,
              let object = try? JSONSerialization.jsonObject(with: data) else { return nil }
        if let array = object as? [Any] { return array.count }
        if let dict = object as? [String: Any] {
            // Common shapes: {"patterns": [...]} or flat keyed entries.
            if let patterns = dict["patterns"] as? [Any] { return patterns.count }
            return dict.count
        }
        return nil
    }
}
