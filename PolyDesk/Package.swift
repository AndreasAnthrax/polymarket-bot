// swift-tools-version: 6.2
// PolyDesk — read-only native macOS dashboard for the polymarket-bot desk.
// Structure mirrors the PokeSwift module spirit (leaf model ← data ← UI ← app) on plain SPM.
import PackageDescription

let package = Package(
    name: "PolyDesk",
    platforms: [.macOS(.v15)],
    targets: [
        .target(
            name: "DeskModel"
        ),
        .target(
            name: "DeskData",
            dependencies: ["DeskModel"],
            linkerSettings: [.linkedLibrary("sqlite3")]
        ),
        .target(
            name: "DeskUI",
            dependencies: ["DeskModel", "DeskData"]
        ),
        .executableTarget(
            name: "PolyDesk",
            dependencies: ["DeskModel", "DeskData", "DeskUI"]
        ),
        .testTarget(
            name: "DeskDataTests",
            dependencies: ["DeskData"],
            resources: [.copy("Fixtures")]
        ),
    ],
    swiftLanguageModes: [.v6]
)
