"""Small picture pop-up in the top-right corner: popup.py IMAGE TITLE DETAIL [SECONDS]

Runs as its own short-lived process. It never takes focus and shows over full-screen apps.
The X, or a click elsewhere on the screen, closes it. Clicking the card closes it and opens the detector window (peek), which shows the latest catch.
"""
import subprocess
import sys
import time
from pathlib import Path

from AppKit import (
    NSAnyEventMask, NSApplication, NSApplicationActivateIgnoringOtherApps,
    NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSBezierPath, NSColor, NSFont,
    NSEvent, NSEventMaskLeftMouseDown, NSEventMaskRightMouseDown,
    NSEventTypeApplicationDefined, NSImage, NSImageView, NSMakeRect, NSPanel, NSRunningApplication, NSScreen, NSStatusWindowLevel,
    NSTextField, NSView, NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorStationary,
    NSWindowStyleMaskBorderless,
)
from Foundation import NSDate, NSDefaultRunLoopMode

RAISE = Path.home() / ".frown-detector" / "raise-peek"  # watched by peek
W, IMAGE_H, TEXT_H, MARGIN = 260, 195, 54, 14
CLOSE = 24  # size of the X
_keep = []


class CloseMark(NSView):
    def drawRect_(self, _):
        NSColor.colorWithWhite_alpha_(0, 0.6).setFill()
        NSBezierPath.bezierPathWithOvalInRect_(self.bounds()).fill()
        NSColor.whiteColor().setStroke()
        cross, a, b = NSBezierPath.bezierPath(), CLOSE * 0.33, CLOSE * 0.67
        for start, end in (((a, a), (b, b)), ((a, b), (b, a))):
            cross.moveToPoint_(start)
            cross.lineToPoint_(end)
        cross.setLineWidth_(2)
        cross.stroke()


class Card(NSView):
    clicked = False    # open the detector
    dismissed = False  # just close

    def acceptsFirstMouse_(self, _):
        return True  # react to the first click even though another app is in front

    def hitTest_(self, _):
        return self  # clicks land here, not on the picture or labels

    def mouseDown_(self, event):
        at = event.locationInWindow()
        # a bigger target than the X itself, so a near miss doesn't open the detector
        if at.x > W - CLOSE - 20 and at.y > IMAGE_H + TEXT_H - CLOSE - 20:
            self.dismissed = True
        else:
            self.clicked = True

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
    card.addSubview_(CloseMark.alloc().initWithFrame_(
        NSMakeRect(W - CLOSE - 8, IMAGE_H + TEXT_H - CLOSE - 8, CLOSE, CLOSE)))
    return card


def watch_outside_clicks():
    """A list that gains the time of every click made in another app."""
    clicks = []
    monitor = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
        NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown, lambda _: clicks.append(time.monotonic()))
    _keep.append(monitor)
    return clicks


def wait(app, seconds, card):
    """Handle events for a while; returns early if the card is clicked."""
    end = NSDate.dateWithTimeIntervalSinceNow_(seconds)
    while not (card.clicked or card.dismissed):
        event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(NSAnyEventMask, end, NSDefaultRunLoopMode, True)
        if event is None:
            return
        app.sendEvent_(event)


def peek_pid():
    out = subprocess.run(["pgrep", "-f", "frown_detector[.]py peek"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def open_detector():
    """Raise the peek window if there is one, else start it, and hand it the focus.

    Started from here, peek inherits the background detector's camera permission. macOS only lets
    the active app pass focus on, so this process becomes active first, then yields to peek. It
    tries only briefly and stops at the first click elsewhere, so it never fights for focus.
    """
    me = NSApplication.sharedApplication()
    me.activateIgnoringOtherApps_(True)
    outside = watch_outside_clicks()
    pid = peek_pid()
    if pid:
        RAISE.touch()  # peek shows its window and the newest catch
    else:
        pid = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve().parent / "frown_detector.py"), "peek"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True).pid
    end, tries = time.monotonic() + 12, 0  # starting up takes a few seconds
    while time.monotonic() < end and tries < 4 and not outside:
        peek = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if peek and peek.isFinishedLaunching():
            if peek.isActive():
                return
            tries += 1
            if me.respondsToSelector_("yieldActivationToApplication:"):
                me.yieldActivationToApplication_(peek)
            peek.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
        pump(me, 0.2)


def pump(app, seconds):
    end = NSDate.dateWithTimeIntervalSinceNow_(seconds)
    while (event := app.nextEventMatchingMask_untilDate_inMode_dequeue_(
            NSAnyEventMask, end, NSDefaultRunLoopMode, True)) is not None:
        app.sendEvent_(event)


def show(image, title, detail, seconds=6.0):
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
        NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
    panel.setLevel_(NSStatusWindowLevel)
    panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | NSWindowCollectionBehaviorFullScreenAuxiliary
                                 | NSWindowCollectionBehaviorStationary)
    panel.setHidesOnDeactivate_(False)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(NSColor.clearColor())
    panel.setHasShadow_(True)
    card = build(image, title, detail)
    panel.setContentView_(card)
    panel.orderFrontRegardless()
    app.finishLaunching()
    shown_at = time.monotonic()

    def outside(_):  # clicked in another app: go away, unless that click was already on its way
        if time.monotonic() - shown_at > 1:
            card.dismissed = True
            # wake the event loop so it goes at once
            app.postEvent_atStart_(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0), False)

    _keep.append(NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
        NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown, outside))
    wait(app, seconds, card)
    for step in range(9, -1, -1):  # fade out; still clickable
        if card.clicked or card.dismissed:
            break
        panel.setAlphaValue_(step / 10)
        wait(app, 0.03, card)
    panel.orderOut_(None)
    if card.clicked:
        open_detector()


if __name__ == "__main__":
    show(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 6.0)
