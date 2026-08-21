# Decision Layer Audit Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make Daily Decision Layer explain itself with run timestamps, source ages, richer notes, evidence, and next actions.

**Architecture:** Keep `decision_layer.py` as the single paper-only aggregator. Extend its JSON contract with source metadata and run timeline fields, then teach PolyDesk to decode and display those fields without breaking older fixture files.

**Tech Stack:** Python stdlib JSON/dataclasses, Swift Codable, SwiftUI, Swift Testing.

---

### Task 1: Extend The JSON Contract

**Files:**
- Modify: `decision_layer.py`
- Test: `python3 decision_layer.py`

**Steps:**
1. Add source metadata objects for every candidate source file.
2. Add candidate `notes`, `evidence`, and `next_action` fields.
3. Add top-level `run_timeline` and `research_notes`.
4. Write `daily_decision_layer.json`, `.txt`, and Discord output from the richer model.

### Task 2: Decode In PolyDesk

**Files:**
- Modify: `PolyDesk/Sources/DeskModel/DecisionLayer.swift`
- Test: `swift test`

**Steps:**
1. Add optional `SourceDetail`, `TimelineEvent`, and `ResearchNote` models.
2. Keep all new fields optional/defaulted so older JSON still decodes.
3. Preserve existing computed properties.

### Task 3: Upgrade The Screen

**Files:**
- Modify: `PolyDesk/Sources/DeskUI/Screens/DecisionLayerScreen.swift`
- Test: `swift test`

**Steps:**
1. Add a run timeline band below the summary cards.
2. Show source timestamp, age, and stale state on each candidate.
3. Add disclosure sections for notes, evidence, next action, vetoes, and source files.
4. Add a small research notes area that records paper-only stock-engine scope.

### Task 4: Verify And Install

**Files:**
- Run: `python3 -m py_compile decision_layer.py`
- Run: `python3 decision_layer.py`
- Run: `swift test`
- Run: `PolyDesk/scripts/build_app.sh`

**Steps:**
1. Compile Python.
2. Generate fresh decision-layer outputs.
3. Run Swift tests.
4. Rebuild PolyDesk.
5. Replace `/Users/andydominguez/Applications/PolyDesk.app` with the rebuilt app and reopen it.
