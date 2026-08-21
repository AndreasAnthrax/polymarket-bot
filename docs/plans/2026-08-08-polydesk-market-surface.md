# PolyDesk Market Surface Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a read-only PolyDesk screen that turns PMXT-style prediction-market rows and world-intel quotes into charts.

**Architecture:** Decode `pmxt_readonly_snapshot.json` and `world_intel_snapshot.json` into `DeskSnapshot`, then render a SwiftUI-native screen from those loaded values. Use flowsurface only as UX inspiration: heatmap, ladder rows, macro strip, and decision overlay.

**Tech Stack:** Swift 6.2, SwiftUI, Swift Charts, existing PolyDesk `DeskModel` / `DeskData` / `DeskUI` modules.

---

### Task 1: Data Model

**Files:**
- Create: `PolyDesk/Sources/DeskModel/MarketSurface.swift`
- Modify: `PolyDesk/Sources/DeskModel/DeskSnapshot.swift`

Add codable structs for PMXT read-only markets and world-intel quotes. Include computed summaries for all markets, tail-risk markets, liquid tail-risk markets, and theme liquidity.

### Task 2: Snapshot Loader

**Files:**
- Modify: `PolyDesk/Sources/DeskData/SnapshotLoader.swift`

Load both new JSON files with the existing `decodable` helper so parse failures keep the previous good value.

### Task 3: Tests

**Files:**
- Create: `PolyDesk/Tests/DeskDataTests/MarketSurfaceTests.swift`
- Create: `PolyDesk/Tests/DeskDataTests/Fixtures/pmxt_readonly_snapshot.json`
- Create: `PolyDesk/Tests/DeskDataTests/Fixtures/world_intel_snapshot.json`
- Modify: `PolyDesk/Tests/DeskDataTests/SystemTests.swift`

Verify decoding, derived tail-risk summary, quote ordering, and fixture-directory loader coverage.

### Task 4: UI Screen

**Files:**
- Create: `PolyDesk/Sources/DeskUI/Screens/MarketSurfaceScreen.swift`
- Modify: `PolyDesk/Sources/DeskModel/LaneID.swift`
- Modify: `PolyDesk/Sources/DeskUI/Screens/RootSplitView.swift`

Add sidebar route and render summary stats, macro strip, theme liquidity heatmap, tail-risk price-band chart, YES/NO ladder rows, and daily decision overlay.

### Task 5: Verification

Run:

```bash
swift test
swift build
```

Expected: all tests pass and the package builds without trading, wallet, or private-key behavior.
