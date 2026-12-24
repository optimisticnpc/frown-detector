"""Small picture pop-up in the top-right corner: popup.py IMAGE TITLE DETAIL [SECONDS]

Runs as its own short-lived process. It never takes focus, lets clicks through, and shows
over full-screen apps.
"""
import sys

from AppKit import (
    NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSBezierPath,
    NSColor, NSFont, NSImage, NSImageView, NSMakeRect, NSPanel, NSScreen, NSStatusWindowLevel,
    NSTextField, NSView, NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel,
)
from Foundation import NSDate, NSRunLoop

W, IMAGE_H, TEXT_H, MARGIN = 260, 195, 54, 14


class Card(NSView):
    def drawRect_(self, _):
        NSColor.colorWithWhite_alpha_(0.1, 1).setFill()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.bounds(), 14, 14).fill()


def label(text, y, size, bold, white):
    field = NSTextField.labelWithString_(text)
    field.setFrame_(NSMakeRect(14, y, W - 28, size + 6))
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    field.setTextColor_(NSColor.colorWithWhite_alpha_(white, 1))
    return field


def build(image, title, detail):
    card = Card.alloc().initWithFrame_(NSMakeRect(0, 0, W, IMAGE_H + TEXT_H))
    card.setWantsLayer_(True)
    card.layer().setCornerRadius_(14)
    card.layer().setMasksToBounds_(True)
    picture = NSImageView.alloc().initWithFrame_(NSMakeRect(0, TEXT_H, W, IMAGE_H))
    picture.setImageScaling_(3)  # proportionally up or down
    picture.setImage_(NSImage.alloc().initWithContentsOfFile_(image))
    card.addSubview_(picture)
    card.addSubview_(label(title, 27, 14, True, 1))
    card.addSubview_(label(detail, 8, 12, False, 0.75))
    return card


def show(image, title, detail, seconds=3.0):
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon, no focus
    screens = NSScreen.screens()
    if not screens:
        return
    area = (NSScreen.mainScreen() or screens[0]).visibleFrame()
    x = area.origin.x + area.size.width - W - MARGIN
    y = area.origin.y + area.size.height - IMAGE_H - TEXT_H - MARGIN
    panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(x, y, W, IMAGE_H + TEXT_H),
        NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
    panel.setLevel_(NSStatusWindowLevel)
    panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | NSWindowCollectionBehaviorStationary)
    panel.setIgnoresMouseEvents_(True)
    panel.setHidesOnDeactivate_(False)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(NSColor.clearColor())
    panel.setHasShadow_(True)
    panel.setContentView_(build(image, title, detail))
    panel.orderFrontRegardless()
    app.finishLaunching()
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(seconds))
    for step in range(9, -1, -1):  # fade out
        panel.setAlphaValue_(step / 10)
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.03))


if __name__ == "__main__":
    show(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 3.0)
