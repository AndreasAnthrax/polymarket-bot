# Paper Lab Risk Lanes Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a contained risky/experimental paper lane and live open-position movement so Paper Lab can learn without making the whole strategy riskier.

**Architecture:** Keep `paper_lab.py` as the source of truth. The runner will split the manual daily budget across configured lane groups, add an aggressive momentum paper book, mark open positions against the latest PMXT snapshot, and emit unrealized/live P&L fields for PolyDesk.

**Tech Stack:** Python 3 JSON runner, Swift Codable models, SwiftUI + Charts, SPM tests.

---

### Task 1: Runner Lane Groups And Live Movement

**Files:**
- Modify: `paper_lab.py`
- Modify: `paper_lab_config.json`

**Steps:**
1. Add `lane_groups` config for core, risk, and experimental daily capital slices.
2. Size books inside their lane group instead of globally when lane groups are present.
3. Add a `pmxt_momentum` source for aggressive paper-only movement tests.
4. Mark open positions against current PMXT YES prices and write unrealized/live P&L.
5. Include lane-group summaries and live movement in text/JSON output.

### Task 2: PolyDesk Decode And Display

**Files:**
- Modify: `PolyDesk/Sources/DeskModel/PaperLab.swift`
- Modify: `PolyDesk/Sources/DeskUI/Screens/PaperLabScreen.swift`

**Steps:**
1. Decode optional book/position unrealized and live P&L fields.
2. Decode optional lane-group summaries.
3. Add summary tiles for unrealized and live P&L.
4. Add a compact Core/Risk/Experimental split panel.
5. Show live movement on book cards and open-position rows.

### Task 3: Verification

**Files:**
- Modify: `PolyDesk/Tests/DeskDataTests/Fixtures/paper_lab_summary.json`
- Modify: `PolyDesk/Tests/DeskDataTests/PaperLabTests.swift`

**Steps:**
1. Update fixture with lane-group and live P&L fields.
2. Assert decoding and totals.
3. Run `python3 -m py_compile paper_lab.py`.
4. Run `python3 paper_lab.py --dry-run`.
5. Run `swift test`.
