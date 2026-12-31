import Foundation
import CoreGraphics
import ImageIO

// 개발 빌드와 배포판(재사용 포함)이 같은 실행 파일의 아이콘을 쓴다.
// swift scripts/app-icon.swift <hejo 실행 파일> <AppIcon.icns>
guard CommandLine.arguments.count == 3 else { exit(2) }
let binary = URL(fileURLWithPath: CommandLine.arguments[1])
let output = URL(fileURLWithPath: CommandLine.arguments[2])
let fm = FileManager.default
let temp = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
try fm.createDirectory(at: temp, withIntermediateDirectories: true)
defer { try? fm.removeItem(at: temp) }
let set = temp.appendingPathComponent("AppIcon.iconset")
let file = temp.appendingPathComponent("AppIcon.icns")

func run(_ executable: URL, _ args: [String]) throws -> Bool {
    let p = Process()
    p.executableURL = executable
    p.arguments = args
    p.environment = ProcessInfo.processInfo.environment.merging(["HEJO_SUPPORT_DIR": temp.path]) { _, new in new }
    try p.run()
    p.waitUntilExit()
    return p.terminationStatus == 0
}

// iconutil이 제한된 환경에서 정상 iconset도 거부할 때만 쓴다.
// 16·32pt 1x는 미리 알파를 곱한 ARGB 평면을 128바이트씩 그대로 기록하고 나머지는 PNG를 담는다.
func smallIcon(_ data: Data, size: Int) throws -> Data {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil), image.width == size, image.height == size,
          let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: size * 4,
                              space: CGColorSpace(name: CGColorSpace.sRGB)!,
                              bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue)
    else { throw CocoaError(.fileReadCorruptFile) }
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: size, height: size))
    guard let buffer = ctx.data else { throw CocoaError(.fileReadCorruptFile) }
    let pixels = withExtendedLifetime(ctx) { Data(bytes: buffer, count: 4 * size * size) }
    var argb = Data("ARGB".utf8)
    for channel in 0..<4 {
        for start in stride(from: 0, to: size * size, by: 128) {
            argb.append(127)
            for i in start..<(start + 128) { argb.append(pixels[4 * i + channel]) }
        }
    }
    return argb
}

func chunk(_ type: String, _ payload: Data) -> Data {
    var length = UInt32(payload.count + 8).bigEndian
    return Data(type.utf8) + withUnsafeBytes(of: &length) { Data($0) } + payload
}

guard try run(binary, ["--make-icon", set.path]) else { throw CocoaError(.fileWriteUnknown) }
if try !run(URL(fileURLWithPath: "/usr/bin/iconutil"), ["-c", "icns", set.path, "-o", file.path]) {
    print("iconutil 변환 실패. PNG 10장을 ICNS로 직접 묶습니다.")
    var body = Data()
    for (size, one, two) in [(16,"ic04","ic11"), (32,"ic05","ic12"), (128,"ic07","ic13"), (256,"ic08","ic14"), (512,"ic09","ic10")] {
        let name = "icon_\(size)x\(size)"
        let png = try Data(contentsOf: set.appendingPathComponent(name + ".png"))
        body.append(chunk(one, size <= 32 ? try smallIcon(png, size: size) : png))
        body.append(chunk(two, try Data(contentsOf: set.appendingPathComponent(name + "@2x.png"))))
    }
    try chunk("icns", body).write(to: file)
}
try Data(contentsOf: file).write(to: output, options: .atomic)
