# Paper Lab Capital Plan Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a manual daily paper-capital input to PolyDesk Paper Lab and show today, 7-day, 30-day, and all-time paper performance synced to scan outputs.

**Architecture:** Keep the paper runner authoritative. `paper_lab.py` owns budget persistence, proportional paper sizing, period summaries, and scan-source metadata in `paper_lab_summary.json`; PolyDesk decodes and displays that state, then writes budget changes and reruns the paper-only script.

**Tech Stack:** Python 3 JSON runner, Swift 6.2 macOS SwiftUI, Swift Charts, SPM tests.

---

### Task 1: Runner Budget And Periods

**Files:**
- Modify: `paper_lab.py`
- Create: `paper_lab_budget.json` at runtime

**Steps:**
1. Add `BUDGET = BOT / "paper_lab_budget.json"`.
2. Add helpers to load/save a daily amount.
3. Size each book's per-candidate paper stake from daily amount divided by active book weights and max-new slots.
4. Add period summaries from open and closed paper positions for today, 7 days, 30 days, and all time.
5. Include scan-source metadata for PMXT, Strategy v2, central-bank/world-intel, decision-layer, and arb files.

### Task 2: Swift Model And UI

**Files:**
- Modify: `PolyDesk/Sources/DeskModel/PaperLab.swift`
- Modify: `PolyDesk/Sources/DeskUI/Screens/PaperLabScreen.swift`
- Modify: `PolyDesk/Sources/DeskData/DeskStore.swift`

**Steps:**
1. Decode optional `capital_plan`, `periods`, and `scan_sources`.
2. Add a Capital Plan panel with daily amount text field and Save & Run button.
3. Write `paper_lab_budget.json`, run `paper_lab.py`, and refresh the snapshot.
4. Add period stat tiles and a compact period chart.
5. Show source freshness badges for the synchronized scan inputs.

### Task 3: Verification

**Files:**
- Modify: `PolyDesk/Tests/DeskDataTests/PaperLabTests.swift`
- Modify: `PolyDesk/Tests/DeskDataTests/Fixtures/paper_lab_summary.json`

**Steps:**
1. Extend fixture with capital plan, periods, and scan sources.
2. Assert decoding and totals.
3. Run `python3 -m py_compile paper_lab.py`.
4. Run `python3 paper_lab.py --daily-budget 1000 --dry-run`.
5. Run `swift test` and `swift build`.
6. Build app, install to `/Users/andydominguez/Applications/PolyDesk.app`, and verify the binary contains the new capital-plan UI.
