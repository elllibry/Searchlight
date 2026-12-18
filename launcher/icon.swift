import AppKit

let output = URL(fileURLWithPath: CommandLine.arguments[1])
let logo = NSImage(contentsOfFile: "static/searchlight.svg")!
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let n = size * scale
        let image = NSBitmapImageRep(bitmapDataPlanes:nil, pixelsWide:n, pixelsHigh:n, bitsPerSample:8,
                                      samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,
                                      bytesPerRow:0,bitsPerPixel:0)!
        let context = NSGraphicsContext(bitmapImageRep:image)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        context.cgContext.scaleBy(x:CGFloat(n)/1024,y:CGFloat(n)/1024)
        NSColor(srgbRed:0.11,green:0.13,blue:0.16,alpha:1).setFill()
        NSBezierPath(roundedRect:NSRect(x:62,y:62,width:900,height:900),xRadius:205,yRadius:205).fill()
        logo.draw(in:NSRect(x:149,y:149,width:726,height:726))
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 1 ? "" : "@2x"
        let file = "icon_\(size)x\(size)\(suffix).png"
        try image.representation(using:.png,properties:[:])!.write(to:output.appendingPathComponent(file))
    }
}
