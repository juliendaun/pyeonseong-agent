// 사람마다 따로 마스크: macOS Vision VNGeneratePersonInstanceMaskRequest.  사용: swift person_instances.swift 입력.jpg 출력접두어
// 출력접두어_1.png, _2.png ... (흑백 마스크, 원본 크기)
import Foundation
import Vision
import CoreImage

let args = CommandLine.arguments
guard args.count == 3, let src = CIImage(contentsOf: URL(fileURLWithPath: args[1])) else { exit(2) }
let req = VNGeneratePersonInstanceMaskRequest()
let h = VNImageRequestHandler(ciImage: src)
try h.perform([req])
guard let o = req.results?.first else { FileHandle.standardError.write("no person\n".data(using: .utf8)!); exit(1) }
let ctx = CIContext()
for i in o.allInstances {
    let buf = try o.generateScaledMaskForImage(forInstances: IndexSet(integer: i), from: h)
    let url = URL(fileURLWithPath: "\(args[2])_\(i).png")
    try ctx.writePNGRepresentation(of: CIImage(cvPixelBuffer: buf), to: url, format: .L8, colorSpace: CGColorSpace(name: CGColorSpace.linearGray)!)
    print(url.path)
}
