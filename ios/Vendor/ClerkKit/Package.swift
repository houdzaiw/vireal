// swift-tools-version: 6.2
import PackageDescription

// ClerkKit core from clerk-ios 1.7.3 (9e496e7bfca9282addb13c056e29129c28bae0f9).
// The app does not use ClerkKitUI, whose dependencies require additional downloads.
let package = Package(
    name: "Clerk",
    platforms: [.iOS(.v17)],
    products: [.library(name: "ClerkKit", targets: ["ClerkKit"])],
    targets: [
        .target(
            name: "ClerkKit",
            path: "Sources/ClerkKit",
            resources: [.process("Resources")],
            swiftSettings: [.enableUpcomingFeature("StrictConcurrency")]
        )
    ]
)
