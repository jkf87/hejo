// One JSON string (image path) in, one JSON array out. Never write screen data to disk.
import Foundation
import ImageIO
import Vision

struct Line: Encodable {
    let x, y, w, h: Int
    let conf: Float
    let text: String
}

func recognize(_ path: String) throws -> [Line] {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return [] }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["ko-KR", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    let width = CGFloat(image.width), height = CGFloat(image.height)
    return (request.results ?? []).compactMap { observation in
        guard let best = observation.topCandidates(1).first else { return nil }
        let box = observation.boundingBox
        return Line(x: Int(box.minX * width), y: Int((1 - box.maxY) * height),
                    w: Int(box.width * width), h: Int(box.height * height),
                    conf: best.confidence, text: best.string)
    }
}

while let line = readLine() {
    autoreleasepool {
        var response: Data
        do {
            let path = try JSONDecoder().decode(String.self, from: Data(line.utf8))
            response = try JSONEncoder().encode(recognize(path))
        } catch {
            response = Data("null".utf8)
        }
        response.append(0x0a)
        FileHandle.standardOutput.write(response)
    }
}
