// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "hejo",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "hejo", path: "Sources/hejo")
    ]
)
