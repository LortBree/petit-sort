import Cocoa

let outDir = CommandLine.arguments[1]
let sizes: [(String, Int)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

func bladePath(_ s: CGFloat) -> CGPath {
    let p = CGMutablePath()
    p.move(to: CGPoint(x: 0.14 * s, y: 0.34 * s))
    p.addQuadCurve(to: CGPoint(x: 0.86 * s, y: 0.66 * s), control: CGPoint(x: 0.45 * s, y: 0.56 * s))
    p.addQuadCurve(to: CGPoint(x: 0.14 * s, y: 0.34 * s), control: CGPoint(x: 0.52 * s, y: 0.44 * s))
    p.closeSubpath()
    return p
}

func drawIcon(px: Int) -> Data {
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
    )!
    let ctx = NSGraphicsContext(bitmapImageRep: rep)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = ctx
    let cg = ctx.cgContext
    let s = CGFloat(px)

    let pad = s * 0.08
    let rect = CGRect(x: pad, y: pad, width: s - 2 * pad, height: s - 2 * pad)
    let bgPath = CGPath(roundedRect: rect, cornerWidth: s * 0.22, cornerHeight: s * 0.22, transform: nil)
    cg.addPath(bgPath)
    cg.clip()

    let bgColors = [
        NSColor(calibratedRed: 0.08, green: 0.09, blue: 0.12, alpha: 1.0).cgColor,
        NSColor(calibratedRed: 0.12, green: 0.14, blue: 0.19, alpha: 1.0).cgColor,
    ] as CFArray
    let bgGrad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: bgColors, locations: [0, 1])!
    cg.drawLinearGradient(bgGrad, start: CGPoint(x: 0, y: s), end: CGPoint(x: s, y: 0), options: [])

    let logoColors = [
        NSColor(calibratedRed: 0.72, green: 0.85, blue: 1.00, alpha: 1.0).cgColor,
        NSColor(calibratedRed: 0.93, green: 0.96, blue: 1.00, alpha: 1.0).cgColor,
        NSColor(calibratedRed: 0.87, green: 0.78, blue: 1.00, alpha: 1.0).cgColor,
    ] as CFArray
    let logoGrad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: logoColors, locations: [0, 0.52, 1])!

    // Hollow orbital ring with transparent gap around diagonal swoosh
    cg.beginTransparencyLayer(auxiliaryInfo: nil)
    let ringPath = CGPath(ellipseIn: CGRect(x: s * 0.27, y: s * 0.27, width: s * 0.46, height: s * 0.46), transform: nil)
    cg.addPath(ringPath)
    cg.setLineWidth(max(1.5, s * 0.095))
    cg.replacePathWithStrokedPath()
    cg.clip()
    cg.drawLinearGradient(logoGrad, start: CGPoint(x: s * 0.2, y: s * 0.8), end: CGPoint(x: s * 0.8, y: s * 0.2), options: [])
    cg.resetClip()

    let cut = bladePath(s)
    cg.setBlendMode(.clear)
    cg.addPath(cut)
    cg.setLineWidth(max(2.0, s * 0.065))
    cg.setLineJoin(.round)
    cg.strokePath()
    cg.addPath(cut)
    cg.fillPath()
    cg.setBlendMode(.normal)
    cg.endTransparencyLayer()

    // Diagonal tapered orbital swoosh
    cg.saveGState()
    cg.addPath(cut)
    cg.clip()
    cg.drawLinearGradient(logoGrad, start: CGPoint(x: s * 0.14, y: s * 0.34), end: CGPoint(x: s * 0.86, y: s * 0.66), options: [])
    cg.restoreGState()

    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

for (name, px) in sizes {
    let url = URL(fileURLWithPath: outDir).appendingPathComponent(name)
    try! drawIcon(px: px).write(to: url)
}
