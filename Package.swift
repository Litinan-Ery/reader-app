// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "ReaderApp",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "reader-app", targets: ["ReaderApp"])],
    dependencies: [],
    targets: [.executableTarget(name: "ReaderApp", path: "Sources/ReaderApp")]
)
