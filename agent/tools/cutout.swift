// 사람 누끼 마스크 두 장: macOS Vision 사람 분할(정밀, 손가락·머리카락 가장자리가 좋음) + 전경 마스크(몸 안쪽이 꽉 참).
// 사용: swift cutout.swift 입력.jpg 사람.png 전경.png   (render_cards.cutout_file 이 둘을 합친다)
import Foundation
import Vision
import CoreImage

let args = CommandLine.arguments
guard args.count == 4, let src = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else {
    FileHandle.standardError.write("usage: cutout in out\n".data(using: .utf8)!); exit(2)
}
let req = VNGeneratePersonSegmentationRequest()
req.qualityLevel = .accurate
req.outputPixelFormat = kCVPixelFormatType_OneComponent8
let handler = VNImageRequestHandler(ciImage: src)
do { try handler.perform([req]) } catch { FileHandle.standardError.write("\(error)\n".data(using: .utf8)!); exit(1) }
guard let obs = req.results?.first else { FileHandle.standardError.write("no person\n".data(using: .utf8)!); exit(1) }
var mask = CIImage(cvPixelBuffer: obs.pixelBuffer)
mask = mask.transformed(by: CGAffineTransform(scaleX: src.extent.width / mask.extent.width, y: src.extent.height / mask.extent.height))
let out = src.applyingFilter("CIBlendWithMask", parameters: [kCIInputBackgroundImageKey: CIImage.empty(), kCIInputMaskImageKey: mask])
let ctx = CIContext()
guard let cs = CGColorSpace(name: CGColorSpace.sRGB) else { exit(1) }
try ctx.writePNGRepresentation(of: out.cropped(to: src.extent), to: URL(fileURLWithPath: args[2]), format: .RGBA8, colorSpace: cs)
let fg = VNGenerateForegroundInstanceMaskRequest()
let h2 = VNImageRequestHandler(ciImage: src)
try h2.perform([fg])
if let o = fg.results?.first {
    let buf = try o.generateScaledMaskForImage(forInstances: o.allInstances, from: h2)
    try ctx.writePNGRepresentation(of: CIImage(cvPixelBuffer: buf), to: URL(fileURLWithPath: args[3]), format: .L8, colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)
}
print(args[2])
