# Factor + Whale Paper Lab Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a paper-only factor map and quarantined crypto whale watch lane to PolyDesk Paper Lab.

**Architecture:** `paper_lab.py` owns summary assembly and writes additive JSON fields. PolyDesk decodes those fields as optional model arrays and renders them in the existing Paper Lab screen. Existing book state and Decision Layer behavior remain unchanged.

**Tech Stack:** Python 3 stdlib JSON runner, Swift Codable models, SwiftUI + Charts, Swift Testing.

---

### Task 1: Python Summary Fields

**Files:**
- Modify: `paper_lab.py`
- Modify: `paper_lab_config.json`

**Steps:**
1. Add `crypto_micro_whale` config using a `watchlist_whale` source.
2. Add watchlist candidate generation that opens one paper-only evidence row.
3. Add force-map assembly from book summaries, positions, source freshness, and watch profiles.
4. Include `factor_forces` and `watch_profiles` in `paper_lab_summary.json`.
5. Run `python3 -m py_compile paper_lab.py` and `python3 paper_lab.py`.

### Task 2: Swift Decode + UI

**Files:**
- Modify: `PolyDesk/Sources/DeskModel/PaperLab.swift`
- Modify: `PolyDesk/Sources/DeskUI/Screens/PaperLabScreen.swift`

**Steps:**
1. Add Codable structs for `FactorForce` and `WatchProfile`.
2. Add optional arrays to `PaperLabSnapshot`.
3. Render factor-force tiles and watch-profile rows above book cards.
4. Keep UI dense and paper-lab focused.

### Task 3: Fixture + Verification

**Files:**
- Modify: `PolyDesk/Tests/DeskDataTests/Fixtures/paper_lab_summary.json`
- Modify: `PolyDesk/Tests/DeskDataTests/PaperLabTests.swift`

**Steps:**
1. Add fixture examples for one force and one watch profile.
2. Assert decode and ranked book behavior still work.
3. Run `swift test`.
4. Build and install `PolyDesk.app` into `/Users/andydominguez/Applications/PolyDesk.app`.
