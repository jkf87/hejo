// 이 맥의 Vision OCR. 그림은 밖으로 나가지 않는다. 사용: ocr <이미지> → JSON [{text,x,y,w,h,conf}] (좌표는 0~1, 위가 y=0)
import Foundation
import Vision
import ImageIO
guard CommandLine.arguments.count > 1,
      let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, nil),
      let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { print("[]"); exit(2) }
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
req.recognitionLanguages = ["en-US", "ko-KR"]
try VNImageRequestHandler(cgImage: img, options: [:]).perform([req])
var out: [[String: Any]] = []
for o in req.results ?? [] {
    guard let c = o.topCandidates(1).first else { continue }
    let b = o.boundingBox
    out.append(["text": c.string, "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height, "conf": c.confidence])
}
let d = try JSONSerialization.data(withJSONObject: out)
print(String(data: d, encoding: .utf8)!)
