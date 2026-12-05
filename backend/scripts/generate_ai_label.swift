// Rebuild the transparent PNG used by the video delivery worker:
// swift backend/scripts/generate_ai_label.swift backend/app/assets/ai_generated_label.png
import AppKit
import Foundation

guard CommandLine.arguments.count == 2 else {
    fatalError("Expected output PNG path")
}

let width = 216
let height = 76
guard let bitmap = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: width,
    pixelsHigh: height,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
), let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
    fatalError("Could not create label bitmap")
}

NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = context
NSColor.clear.setFill()
NSRect(x: 0, y: 0, width: width, height: height).fill()
NSColor(calibratedWhite: 0.04, alpha: 0.9).setFill()
NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: width, height: height), xRadius: 14, yRadius: 14).fill()
let paragraph = NSMutableParagraphStyle()
paragraph.alignment = .center
("AI生成" as NSString).draw(
    in: NSRect(x: 8, y: 8, width: width - 16, height: height - 16),
    withAttributes: [
        .font: NSFont.systemFont(ofSize: 46, weight: .bold),
        .foregroundColor: NSColor.white,
        .paragraphStyle: paragraph,
    ]
)
NSGraphicsContext.restoreGraphicsState()

guard let png = bitmap.representation(using: .png, properties: [:]) else {
    fatalError("Could not encode label PNG")
}
try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
