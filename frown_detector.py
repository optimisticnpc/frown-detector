"""Frown detector: watches the webcam and nudges you when you hold a frown.

Uses MediaPipe Face Landmarker locally. Nothing is sent anywhere; the only images kept are
snapshots of caught frowns in ~/.frown-detector/catches/ (last 300).
MediaPipe finds the face; the signal is the vertical frown lines themselves: how strongly
brightness varies from left to right across the skin between the brows. (MediaPipe's own
browDown score was dropped: it missed real frowns and fired when looking down.)

Commands:
  calibrate          record relaxed vs frowning face (optional, has working defaults)
  run [--show]       watch and alert; --show opens a preview window with the score
  peek               live preview: score, browse catches, mark 'Not a frown'; Cmd+W to close
  last               open the most recent caught-frown snapshot
  stats [--text]     open the stats page (or print a plain table)
  popup on|off       switch the picture pop-up on or off (also a button in peek)
  test-image PATH    print the signals for one photo
"""

import argparse
import csv
import ctypes
import json
import subprocess
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from statistics import median

import cv2
import mediapipe as mp
import numpy as np

import stats_page
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    FaceLandmarker,
    FaceLandmarkerOptions,
    RunningMode,
)

STATE_DIR = Path.home() / ".frown-detector"
MODEL = STATE_DIR / "face_landmarker.task"
CALIBRATION = STATE_DIR / "calibration.json"
LOG = STATE_DIR / "episodes.csv"
WATCH = STATE_DIR / "watch.json"        # seconds per hour with your brows in view
STATS_PAGE = STATE_DIR / "stats.html"
SETTINGS = STATE_DIR / "settings.json"  # {"popup": true}
RAISE = STATE_DIR / "raise-peek"  # touched by popup.py when the pop-up is clicked
POPUP_IMAGE = STATE_DIR / "popup.jpg"   # last pop-up picture, overwritten each time

# Face mesh landmark ids
INNER_BROW_R, INNER_BROW_L = 55, 285
EYE_OUTER_R, EYE_OUTER_L = 33, 263
NOSE_TIP = 1

SOUND = "/System/Library/Sounds/Tink.aiff"
WINDOW = "Frown detector"
CATCHES = STATE_DIR / "catches"   # snapshot each time a frown is caught (local only)
NOT_FROWNS = STATE_DIR / "not-frowns"   # catches you marked "Not a frown"
CATCHES_KEEP = 300
LABELS_KEEP = 5
# Lines signal on 31 saved photos of one person: real frowns 2.4-4.4, everything else <= 1.6.
DEFAULT_RELAXED, DEFAULT_FROWN = 1.0, 3.0
MIN_SPAN = 1.0     # frown must read at least this much above relaxed
MAX_TURN = 0.4     # head turned further sideways than this: can't see between the brows


def make_landmarker(mode):
    if not MODEL.exists():
        sys.exit(f"Model missing at {MODEL}. See README for the download command.")
    return FaceLandmarker.create_from_options(
        FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL)),
            running_mode=mode,
            num_faces=1,
        )
    )


def frown_lines(frame, lm):
    """Strength of vertical lines between the brows, on a crop levelled and scaled to the face."""
    h, w = frame.shape[:2]

    def pt(i):
        return np.array([lm[i].x * w, lm[i].y * h])

    a, b = pt(EYE_OUTER_R), pt(EYE_OUTER_L)
    eye_w = np.linalg.norm(b - a)
    ex = (b - a) / eye_w
    ey = np.array([-ex[1], ex[0]])
    c = (pt(INNER_BROW_R) + pt(INNER_BROW_L)) / 2 - ey * 0.06 * eye_w
    dx, dy = ex * 0.13 * eye_w, ey * 0.16 * eye_w
    m = cv2.getAffineTransform(np.float32([c - dx - dy, c + dx - dy, c - dx + dy]),
                               np.float32([[0, 0], [64, 0], [0, 80]]))
    g = cv2.cvtColor(cv2.warpAffine(frame, m, (64, 80), flags=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    g = g.astype(np.float32) / max(1.0, float(g.mean()))
    detail = cv2.GaussianBlur(g, (0, 0), 1.5) - cv2.GaussianBlur(g, (0, 0), 6)
    return float(detail[8:72, 8:56].mean(0).std() * 100)  # vertical lines survive the column mean


def features(result, frame):
    """Frown-line strength for the first face, or None if there's no face or it's turned away."""
    if not result.face_landmarks:
        return None
    lm = result.face_landmarks[0]
    left, right = lm[NOSE_TIP].x - lm[EYE_OUTER_R].x, lm[EYE_OUTER_L].x - lm[NOSE_TIP].x
    if abs(left - right) > MAX_TURN * abs(left + right):
        return None
    return frown_lines(frame, lm)


def to_mp_image(frame_bgr):
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)


def list_cameras():
    """AVCaptureDevices in the order OpenCV numbers them (sorted by unique id)."""
    import objc
    from Foundation import NSBundle
    NSBundle.bundleWithPath_("/System/Library/Frameworks/AVFoundation.framework").load()
    devices = objc.lookUpClass("AVCaptureDevice")
    found = [*devices.devicesWithMediaType_("vide"), *devices.devicesWithMediaType_("muxx")]
    return sorted(found, key=lambda d: str(d.uniqueID()))


def is_iphone(device):
    return bool(device.respondsToSelector_("isContinuityCamera") and device.isContinuityCamera())


def mac_camera_index():
    """The Mac's own camera, else a plugged-in webcam, never an iPhone. None if there isn't one.

    Index 0 isn't safe: when an iPhone connects (Continuity Camera) it can take that slot.
    """
    cameras = list_cameras()
    for wanted in (lambda d: "BuiltIn" in str(d.deviceType()), lambda d: not is_iphone(d)):
        for i, d in enumerate(cameras):
            if wanted(d) and not is_iphone(d):
                return i
    return None


def _core_graphics():
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    cg.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
    cg.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
    cg.CGEventSourceSecondsSinceLastEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
    return cg


CG = _core_graphics()


def screen_off():
    """True when the display is asleep or the Mac is locked."""
    import objc
    if CG.CGDisplayIsAsleep(CG.CGMainDisplayID()):
        return True
    ref = CG.CGSessionCopyCurrentDictionary()
    if not ref:
        return False
    session = objc.objc_object(c_void_p=ref)
    locked = bool(session.get("CGSSessionScreenIsLocked", False))
    ctypes.CDLL(None).CFRelease(ctypes.c_void_p(ref))  # we own the copy
    return locked


def idle_seconds():
    """Seconds since the last keyboard, mouse or trackpad input."""
    return CG.CGEventSourceSecondsSinceLastEventType(1, 0xFFFFFFFF)


class Camera:
    RETRY = 5   # seconds without a picture before reopening the camera
    AWAY = 120  # no face and no input for this long = away, so switch the camera off

    def __init__(self, index=None):
        self.index = index
        self.cap = None
        self.open()
        if self.cap is None:
            sys.exit(
                "Couldn't open the Mac's camera. On macOS, allow camera access for your "
                "terminal app in System Settings > Privacy & Security > Camera."
            )
        self.last_ok = self.last_face = time.monotonic()
        self.paused, self.next_check = False, 0.0
        self.face_box = None  # (x1, y1, x2, y2) in pixels, from the last frame
        self.notice = ""  # why there's no picture, shown in peek
        self.landmarker = make_landmarker(RunningMode.IMAGE)

    def open(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None
        index = mac_camera_index() if self.index is None else self.index
        if index is not None:
            cap = cv2.VideoCapture(index)
            if cap.isOpened():
                self.cap = cap

    def read(self):
        """(frame, frown lines or None). While the camera is away the frame is black, so peek stays usable."""
        if time.monotonic() >= self.next_check:
            self.next_check = time.monotonic() + 1
            self.check_away()
        if self.paused:
            self.notice = "Camera off while you're away"
            return self.blank(), None
        ok, frame = self.cap.read() if self.cap is not None else (False, None)
        if not ok:
            if time.monotonic() - self.last_ok > self.RETRY:
                print("No picture from the camera, reopening it.")
                self.open()
                self.last_ok = time.monotonic()
            self.notice = "Waiting for the camera..."
            return self.blank(), None
        self.notice = ""
        self.last_ok = time.monotonic()
        result = self.landmarker.detect(to_mp_image(frame))
        self.face_box = None
        if result.face_landmarks:
            self.last_face = self.last_ok
            h, w = frame.shape[:2]
            xs, ys = [p.x * w for p in result.face_landmarks[0]], [p.y * h for p in result.face_landmarks[0]]
            self.face_box = (min(xs), min(ys), max(xs), max(ys))
        return frame, features(result, frame)

    def check_away(self):
        """Let go of the camera (green light off) when nobody's there; take it back on return."""
        if self.paused:
            away = screen_off() or idle_seconds() > 5  # any input brings it back
        else:
            away = screen_off() or min(time.monotonic() - self.last_face, idle_seconds()) > self.AWAY
        if away and not self.paused:
            print(f"{datetime.now():%H:%M:%S} Away, camera off.")
            if self.cap is not None:
                self.cap.release()
                self.cap = None
        elif self.paused and not away:
            print(f"{datetime.now():%H:%M:%S} Back, camera on.")
            self.open()
            self.last_ok = self.last_face = time.monotonic()
        self.paused = away

    @staticmethod
    def blank():
        return np.zeros((1080, 1920, 3), np.uint8)

    def close(self):
        if self.cap is not None:
            self.cap.release()
        self.landmarker.close()


# ---------- scoring ----------

def load_calibration():
    if CALIBRATION.exists():
        cal = json.loads(CALIBRATION.read_text())
        if cal.get("signal") == "lines":
            return cal
    return {"signal": "lines", "relaxed": DEFAULT_RELAXED, "frown": DEFAULT_FROWN, "labels": {}}


def cal_stamp():
    return CALIBRATION.stat().st_mtime if CALIBRATION.exists() else 0


def score(lines, cal):
    """0 = your relaxed face, 1 = your frown."""
    span = max(MIN_SPAN, cal["frown"] - cal["relaxed"])
    return max(-0.5, min(1.5, (lines - cal["relaxed"]) / span))


# ---------- alerts ----------

def popup_on():
    """The pop-up setting, on unless switched off. Read at each catch, so changes apply straight away."""
    try:
        return bool(json.loads(SETTINGS.read_text()).get("popup", True))
    except (OSError, ValueError):
        return True


def set_popup(on):
    SETTINGS.write_text(json.dumps({"popup": on}))


def play_sound():
    subprocess.Popen(["afplay", SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def notify(message):
    subprocess.Popen(
        ["osascript", "-e", f'display notification "{message}" with title "Frown detector"'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def face_crop(frame, box):
    """Mirrored 4:3 close-up around the face, or the whole frame if the face wasn't located."""
    h, w = frame.shape[:2]
    if box:
        x1, y1, x2, y2 = box
        ch = min(h, w * 3 / 4, max((y2 - y1) * 1.5, (x2 - x1) * 1.3))
        cw = ch * 4 / 3
        x = int(max(0, min(w - cw, (x1 + x2) / 2 - cw / 2)))
        y = int(max(0, min(h - ch, (y1 + y2) / 2 - ch / 2)))
        frame = frame[y:y + int(ch), x:x + int(cw)]
    return cv2.flip(frame, 1)


def show_popup(frame, box, title, detail, seconds):
    """Picture of the frown in the top-right corner for a few seconds; a click opens peek (popup.py)."""
    cv2.imwrite(str(POPUP_IMAGE), face_crop(frame, box))
    subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "popup.py"),
                      str(POPUP_IMAGE), title, detail, str(seconds)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------- commands ----------

def collect(cam, seconds, label):
    samples, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        _, feat = cam.read()
        if feat is not None:
            samples.append(feat)
    if len(samples) < 5:
        cam.close()
        sys.exit(f"Couldn't see your face well enough during '{label}'. Check lighting and framing.")
    return median(samples)


def cmd_calibrate(args):
    cam = Camera(args.camera)
    print("Calibration. Sit as you normally do at your desk.\n")
    input("1/2  Relax your face completely, look at the screen, then press Enter...")
    relaxed = collect(cam, 6, "relaxed")
    print("     got it.")
    input("2/2  Now frown the way you do when concentrating (not exaggerated), press Enter and hold...")
    frown = collect(cam, 6, "frown")
    cam.close()
    print("     got it.\n")

    print(f"  frown lines: relaxed {relaxed:.2f}, frowning {frown:.2f}")
    if frown - relaxed < MIN_SPAN:
        print("\nToo similar, so nothing was saved. Try a stronger frown or better light.")
        return
    STATE_DIR.mkdir(exist_ok=True)
    CALIBRATION.write_text(json.dumps({"signal": "lines", "relaxed": relaxed, "frown": frown, "labels": {},
                                       "calibrated_at": datetime.now().isoformat(timespec="seconds")}, indent=2))
    print(f"\nSaved to {CALIBRATION}.")


def log_episode(start, end, peak):
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["start", "end", "seconds", "peak_score"])
        w.writerow([start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"),
                    round((end - start).total_seconds(), 1), round(peak, 2)])


def add_label(cal, cls, recent):
    """Record a 'relaxed' or 'frown' label from the last ~2 s; baseline = median of recent labels.
    Returns (sample, n_labels), or (sample, None) if refused because the two faces would read
    too alike (or the wrong way round)."""
    sample = median(recent)
    lst = (cal.get("labels", {}).get(cls, []) + [sample])[-LABELS_KEEP:]
    new = dict(cal, **{cls: median(lst)})
    if new["frown"] - new["relaxed"] < MIN_SPAN:
        return sample, None
    cal[cls] = new[cls]
    cal.setdefault("labels", {})[cls] = lst
    cal[f"{cls}_labelled_at"] = datetime.now().isoformat(timespec="seconds")
    CALIBRATION.write_text(json.dumps(cal, indent=2))
    return sample, len(lst)


def save_catch(frame):
    CATCHES.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(CATCHES / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.jpg"), frame)
    for old in sorted(CATCHES.glob("*.jpg"))[:-CATCHES_KEEP]:
        old.unlink()


def catch_time(path):
    return datetime.strptime(path.stem, "%Y-%m-%d_%H-%M-%S")


def list_catches():
    return sorted(CATCHES.glob("*.jpg")) if CATCHES.exists() else []


def catch_summary():
    """(latest catch path, its datetime, catches today) or (None, None, 0)."""
    files = list_catches()
    if not files:
        return None, None, 0
    today = f"{datetime.now():%Y-%m-%d}"
    return files[-1], catch_time(files[-1]), sum(f.stem.startswith(today) for f in files)


def mark_not_frown(path):
    """Move a catch out of the count (stats skip it too). Returns its new path, for undo."""
    NOT_FROWNS.mkdir(parents=True, exist_ok=True)
    return path.rename(NOT_FROWNS / path.name)


def undo_not_frown(path):
    return path.rename(CATCHES / path.name)


def ago(when):
    mins = int((datetime.now() - when).total_seconds() // 60)
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 24 * 60:
        return f"{mins // 60} h {mins % 60} min ago"
    return f"{when:%a %d %b}"


def on_mouse(event, x, y, flags, clicks):
    if event == cv2.EVENT_LBUTTONUP:
        clicks.append((x, y))


_close_flags = []   # lists to append to when Cmd+W / Cmd+Q is chosen
_keep = []          # keep Cocoa objects alive


def _closer_class():
    """An NSObject subclass whose closePeek: action flags the loop to close (defined once)."""
    from Foundation import NSObject

    class FrownPeekCloser(NSObject):
        def closePeek_(self, sender):
            for flag in _close_flags:
                flag.append(True)

    return FrownPeekCloser


def install_cmd_w(close_requested):
    """OpenCV windows have no menu, so Cmd+W does nothing. Give the app a real menu
    with Close (Cmd+W) and Quit (Cmd+Q) that ask the loop to close."""
    try:
        from AppKit import (NSApplication, NSApplicationActivationPolicyRegular, NSImage,
                            NSMenu, NSMenuItem)
        app = NSApplication.sharedApplication()
        # Started from Terminal, Python runs as a background helper with no menu bar, so
        # macOS never delivers Cmd+W to it. A regular app gets a menu bar and Dock icon.
        app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        icon = Path(__file__).with_name("icon.png")
        if icon.exists():
            app.setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(icon)))
        _close_flags.append(close_requested)
        closer = _closer_class().alloc().init()
        menubar = NSMenu.alloc().init()
        app_item = NSMenuItem.alloc().init()
        menubar.addItem_(app_item)
        app_menu = NSMenu.alloc().initWithTitle_("Frown Detector")
        for title, key in (("Close Peek", "w"), ("Quit Peek", "q")):
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "closePeek:", key)
            item.setTarget_(closer)
            app_menu.addItem_(item)
        app_item.setSubmenu_(app_menu)
        app.setMainMenu_(menubar)
        app.finishLaunching()  # OpenCV never "launches" the app, so the menu wasn't live
        _keep.extend([closer, menubar])
    except Exception as e:
        print(f"Cmd+W unavailable: {e}")


def cmd_held():
    """OpenCV's waitKey swallows key events (menus never see Cmd+W) and returns only the
    character, so check whether Cmd is down right now."""
    try:
        from AppKit import NSEvent, NSEventModifierFlagCommand
        return bool(NSEvent.modifierFlags() & NSEventModifierFlagCommand)
    except Exception:
        return False


def raise_stamp():
    return RAISE.stat().st_mtime_ns if RAISE.exists() else 0


FRONT_SECONDS = 10


def set_window_level(level):
    from AppKit import NSApplication
    app = NSApplication.sharedApplication()
    for window in app.windows():
        if window.title() == WINDOW:
            if window.isMiniaturized():
                window.deminiaturize_(None)
            window.setLevel_(level)
            if level:
                window.orderFrontRegardless()
    return app


def bring_to_front():
    """Raise the preview. macOS keeps a background app's window behind the one in use, so float
    it above everything for a moment; settle_window puts it back to normal."""
    try:
        set_window_level(3).activateIgnoringOtherApps_(True)  # 3 = floating
    except Exception as e:
        print(f"Couldn't raise the window: {e}")
    return time.monotonic()


def last_click():
    """When the mouse was last clicked, anywhere on the screen (monotonic time)."""
    ago = min(CG.CGEventSourceSecondsSinceLastEventType(1, kind) for kind in (1, 3))  # left, right
    return time.monotonic() - ago


def settle_window(raised_at):
    """Stop floating at the next click, or after a few seconds. Returns the new
    raised_at. Doesn't go by isActive(): macOS can report focus as granted and then take it back."""
    now = time.monotonic()
    # wait a moment after the click, so the clicked app is in front before this drops behind it
    clicked_away = raised_at + 0.5 < last_click() < now - 0.2
    if now - raised_at <= FRONT_SECONDS and not clicked_away:
        return raised_at
    try:
        set_window_level(0)
    except Exception as e:
        print(f"Couldn't settle the window: {e}")
    return None


def draw_text(img, text, org, scale=0.7, color=(255, 255, 255)):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4)  # outline
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2)


def load_watch():
    try:
        return json.loads(WATCH.read_text())
    except (OSError, ValueError):
        return {"since": datetime.now().isoformat(timespec="seconds"), "hours": {}}


def save_watch(watch):
    tmp = WATCH.with_suffix(".tmp")
    tmp.write_text(json.dumps(watch, indent=1))
    tmp.replace(WATCH)


def cmd_run(args):
    cal = load_calibration()
    cam = Camera(args.camera)
    frame_gap = 1 / args.fps
    smoothed = 0.0
    frown_since = None      # monotonic time the current frown began
    episode_start = None    # wall-clock start, for logging
    peak = 0.0
    last_alert = -1e9
    window_ready = False
    clicks = []                          # mouse clicks in the preview, consumed each frame
    close_requested = []                 # set by Cmd+W / Cmd+Q
    raised_at = None                     # when the window was floated to the front
    # a file, not a signal: signals don't reach Python once the camera is open
    last_raise = raise_stamp()
    recent = deque(maxlen=max(5, int(args.fps * 2)))  # last ~2 s of features, for the label buttons
    cal_mtime, last_cal_check = cal_stamp(), time.monotonic()
    snapped = False                      # snapshot taken for the current frown episode
    message, message_until = "", 0.0     # short on-screen confirmation in peek
    thumb, thumb_info, last_thumb_check = None, ("No catches yet", ""), -1e9
    shown = None                         # catch on display; None = follow the newest
    shown_path, undo_path = None, None   # what the catch buttons act on
    popup_setting = popup_on()           # shown on the peek button
    best_score, best_frame, best_box = -1.0, None, None  # clearest frame of the current frown
    watch, last_seen, last_watch_save = load_watch(), None, time.monotonic()

    if args.peek:
        print("Peek: live score only, no alerts or logging. Press q or close the window to stop.")
    print(f"Watching (threshold {args.threshold}, hold {args.hold}s, cooldown {args.cooldown}s). Ctrl+C to stop.")
    try:
        while True:
            tick = time.monotonic()
            frame, feat = cam.read()
            if frame is None:
                time.sleep(0.5)
                continue

            # pick up a relaxed-baseline reset made from peek, without restarting
            if tick - last_cal_check > 5:
                last_cal_check = tick
                m = cal_stamp()
                if m != cal_mtime:
                    cal, cal_mtime = load_calibration(), m
                    print("Calibration reloaded.")

            if feat is None:
                smoothed *= 0.5  # no face: decay, don't count as frowning
            else:
                recent.append(feat)
                raw = score(feat, cal)
                smoothed = 0.6 * smoothed + 0.4 * raw

            frowning = smoothed >= args.threshold
            now = time.monotonic()
            if not args.peek:
                if feat is not None:
                    if last_seen is not None and now - last_seen < 5:  # longer gap = asleep or away
                        hour = f"{datetime.now():%Y-%m-%dT%H}"
                        watch["hours"][hour] = round(watch["hours"].get(hour, 0) + now - last_seen, 2)
                    last_seen = now
                if now - last_watch_save > 60:
                    save_watch(watch)
                    last_watch_save = now
            if frowning:
                if frown_since is None:
                    frown_since, episode_start, peak, snapped = now, datetime.now(), smoothed, False
                    best_score, best_frame, best_box = -1.0, frame.copy(), None
                peak = max(peak, smoothed)
                held = now - frown_since
                if not snapped and feat is not None and raw > best_score:
                    best_score, best_frame, best_box = raw, frame.copy(), cam.face_box  # before any overlay is drawn
                if not args.peek and held >= args.hold:
                    caught, remind = not snapped, now - last_alert >= args.cooldown
                    if caught:
                        save_catch(best_frame)
                        snapped = True
                    if remind:
                        last_alert = now
                        play_sound()
                    count = catch_summary()[2]
                    if args.popup > 0 and popup_on() and (caught or remind):
                        show_popup(best_frame, best_box, "Relax your brow",
                                   f"Frown strength {best_score:.0%}, {count} today", args.popup)
                    elif remind:
                        notify(f"Relax your brow ({count} today)")
            elif frown_since is not None:
                if snapped:
                    log_episode(episode_start, datetime.now(), peak)
                frown_since = None

            if args.show:
                frame = cv2.flip(frame, 1)  # mirror image, like a video call (saved photos aren't flipped)
                if cam.notice:
                    draw_text(frame, cam.notice, (620, 560), 1.5)
                color = (0, 0, 255) if frowning else (0, 200, 0)
                label = "can't see your brows" if feat is None else f"frown {smoothed:.2f}"
                cv2.putText(frame, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, color, 2)
                w = frame.shape[1]
                bar = int(max(0.0, min(1.0, smoothed)) * (w - 40))
                cv2.rectangle(frame, (20, 60), (20 + bar, 80), color, -1)
                tx = 20 + int(args.threshold * (w - 40))
                cv2.line(frame, (tx, 55), (tx, 85), (255, 255, 255), 2)
                h = frame.shape[0]
                if feat is not None:
                    draw_text(frame, f"frown lines {feat:.1f}   relaxed {cal['relaxed']:.1f}"
                                     f"   frown {cal['frown']:.1f}", (20, 115))

                # catches: thumbnail top-right, refreshed every 5 s or after a click
                if tick - last_thumb_check > 5:
                    last_thumb_check = tick
                    popup_setting = popup_on()
                    files = list_catches()
                    if shown not in files:
                        shown = None
                    shown_path = shown or (files[-1] if files else None)
                    if shown_path:
                        img = cv2.imread(str(shown_path))
                        tw = w // 4
                        thumb = cv2.resize(img, (tw, int(img.shape[0] * tw / img.shape[1]))) if img is not None else None
                        thumb = cv2.flip(thumb, 1) if thumb is not None else None
                        when = catch_time(shown_path)
                        title = "Caught" if shown else "Last caught"
                        thumb_info = (f"{title} {when:%H:%M} ({ago(when)})", f"Caught today: {catch_summary()[2]}")
                    else:
                        thumb, thumb_info = None, ("No catches yet", "")
                x0 = w - (w // 4) - 20
                thumb_rect = None
                y = 110
                if thumb is not None:
                    th, tw = thumb.shape[:2]
                    frame[100:100 + th, x0:x0 + tw] = thumb
                    thumb_rect = (x0, 100, x0 + tw, 100 + th)
                    cv2.rectangle(frame, (x0 - 2, 98), (x0 + tw + 1, 101 + th), (0, 0, 255), 2)
                    y = 100 + th + 25
                for line in thumb_info:
                    if line:
                        draw_text(frame, line, (x0, y), 0.6)
                        y += 25

                # label buttons, bottom-left: click while relaxed / while frowning
                buttons = {"relaxed": (20, h - 75, 240, h - 20), "frown": (260, h - 75, 480, h - 20),
                           "stats": (500, h - 75, 620, h - 20), "popup": (640, h - 75, 860, h - 20)}
                specs = [("relaxed", "I'm relaxed", (60, 160, 60)), ("frown", "I'm frowning", (50, 50, 200)),
                         ("stats", "Stats", (150, 100, 30)),
                         ("popup", "Pop-up: on" if popup_setting else "Pop-up: off",
                          (150, 100, 30) if popup_setting else (90, 90, 90))]
                bw = w // 4
                if shown_path:  # under the catch photo: older / newer / not a frown
                    buttons["older"] = (x0, y, x0 + bw // 6, y + 45)
                    buttons["newer"] = (x0 + bw // 6 + 8, y, x0 + bw // 3 + 8, y + 45)
                    buttons["not"] = (x0 + bw // 3 + 16, y, x0 + bw, y + 45)
                    specs += [("older", "<", (90, 90, 90)), ("newer", ">", (90, 90, 90)),
                              ("not", "Not a frown", (150, 100, 30))]
                if undo_path:
                    buttons["undo"] = (x0, y + 55, x0 + bw, y + 100)
                    specs.append(("undo", f"Undo ({catch_time(undo_path):%H:%M})", (90, 90, 90)))
                for name, text, col in specs:
                    x1, y1, x2, y2 = buttons[name]
                    cv2.rectangle(frame, (x1, y1), (x2, y2), col, -1)
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 255, 255), 2)
                    draw_text(frame, text, (x1 + 14, y2 - 15), 0.75)
                draw_text(frame, "click the catch photo to see it full size  |  Cmd+W = close", (880, h - 38), 0.6)
                if time.monotonic() < message_until:
                    draw_text(frame, message, (20, h - 95), 0.7, (0, 255, 255))

                if not window_ready:
                    cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
                    cv2.setMouseCallback(WINDOW, on_mouse, clicks)
                    install_cmd_w(close_requested)
                cv2.imshow(WINDOW, frame)
                if not window_ready:
                    raised_at = bring_to_front()
                    window_ready = True
                if raise_stamp() != last_raise:
                    last_raise = raise_stamp()
                    raised_at = bring_to_front()
                    shown, last_thumb_check = None, -1e9  # show the newest catch
                key = cv2.waitKey(1) & 0xFF
                if raised_at:
                    raised_at = settle_window(raised_at)
                if key == ord("q") or close_requested or (key in (ord("w"), ord("W")) and cmd_held()):
                    print("Closed.")
                    break
                cls = None
                while clicks:
                    cx, cy = clicks.pop(0)
                    for name, (x1, y1, x2, y2) in buttons.items():
                        if x1 <= cx <= x2 and y1 <= cy <= y2:
                            cls = name
                    if thumb_rect and thumb_rect[0] <= cx <= thumb_rect[2] and thumb_rect[1] <= cy <= thumb_rect[3]:
                        open_catches()
                if cls == "stats":
                    open_stats()
                elif cls == "popup":
                    popup_setting = not popup_setting
                    set_popup(popup_setting)
                    message = ("Pop-up on: shows a close-up when a frown is caught" if popup_setting
                               else "Pop-up off: plain notifications instead")
                    message_until = time.monotonic() + 3
                elif cls in ("older", "newer") and shown_path:
                    files = list_catches()
                    if shown_path in files:
                        i = files.index(shown_path) + (1 if cls == "newer" else -1)
                        i = max(0, min(len(files) - 1, i))
                        shown = None if i == len(files) - 1 else files[i]
                    last_thumb_check = -1e9
                elif cls in ("not", "undo"):
                    try:
                        if cls == "not":
                            files = list_catches()
                            i = files.index(shown_path)
                            undo_path = mark_not_frown(shown_path)
                            message = f"Marked {catch_time(undo_path):%H:%M} as not a frown"
                            if shown:  # browsing: carry on to the next older one
                                shown = files[i - 1] if i else None
                        else:
                            shown, undo_path = undo_not_frown(undo_path), None
                            message = "Put back"
                    except (OSError, ValueError):
                        message = "That photo has moved or gone"
                    message_until, last_thumb_check = time.monotonic() + 3, -1e9
                elif cls and recent:
                    sample, n = add_label(cal, cls, recent)
                    if n is None:
                        message = (f"Not saved: lines {sample:.1f} doesn't fit a {cls} face "
                                   f"(relaxed {cal['relaxed']:.1f}, frown {cal['frown']:.1f})")
                    else:
                        cal_mtime = cal_stamp()
                        message = f"Saved {cls} label ({n} of last {LABELS_KEEP}): lines {sample:.1f}"
                    message_until = time.monotonic() + 3
                    print(message)
                try:  # red close button: property goes negative once the window is destroyed.
                    # (0 just means hidden or behind another window, so don't quit on that.)
                    if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 0:
                        print("Preview window closed.")
                        break
                except cv2.error:
                    print("Preview window closed.")
                    break

            time.sleep(max(0.0, frame_gap - (time.monotonic() - tick)))
    except KeyboardInterrupt:
        print("Interrupted (Ctrl+C).")
    finally:
        if frown_since is not None and snapped:
            log_episode(episode_start, datetime.now(), peak)
        if not args.peek:
            save_watch(watch)
        cam.close()
        cv2.destroyAllWindows()
        print("\nStopped.")


def load_episodes():
    """[(start, end, seconds)], leaving out any whose photo was marked "Not a frown"."""
    rejected = [catch_time(p) for p in NOT_FROWNS.glob("*.jpg")] if NOT_FROWNS.exists() else []
    episodes = []
    if LOG.exists():
        with LOG.open() as f:
            for row in csv.DictReader(f):
                start, end = datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"])
                if not any(start <= t <= end for t in rejected):
                    episodes.append((start, end, float(row["seconds"])))
    return episodes


def reliable_from():
    """Optional date in reliable-from.txt: earlier days are shown as not comparable."""
    path = STATE_DIR / "reliable-from.txt"
    return path.read_text().strip() if path.exists() else ""


def open_stats():
    photos = {catch_time(p): p for p in list_catches()}
    watch = load_watch() if WATCH.exists() else {}
    subprocess.Popen(["open", str(stats_page.build(load_episodes(), photos, watch, STATS_PAGE,
                                              reliable_from()))])


def cmd_stats(args):
    if not args.text:
        open_stats()
        return
    days = {}
    for start, _, secs in load_episodes():
        n, total = days.get(start.date(), (0, 0.0))
        days[start.date()] = (n + 1, total + secs)
    print(f"{'date':10}  episodes  frown-minutes")
    for d in sorted(days)[-args.days:]:
        n, secs = days[d]
        print(f"{d}  {n:8}  {secs / 60:13.1f}")


def open_catches(limit=30):
    """Open recent catch photos in Preview, newest first (arrow keys to flip through)."""
    files = list_catches()[::-1][:limit]
    if files:
        subprocess.Popen(["open", "-a", "Preview", *map(str, files)])


def cmd_last(args):
    path, when, n_today = catch_summary()
    if not path:
        print("No frowns caught yet.")
        return
    print(f"Last caught {when:%a %d %b %H:%M} ({ago(when)}). Caught today: {n_today}.")
    open_catches()


def cmd_test_image(args):
    frame = cv2.imread(args.path)
    if frame is None:
        sys.exit(f"Couldn't read {args.path}")
    with make_landmarker(RunningMode.IMAGE) as lmk:
        feat = features(lmk.detect(to_mp_image(frame)), frame)
    if feat is None:
        print("No face found, or turned too far to the side.")
        return
    print(f"frown lines {feat:.2f}   score {score(feat, load_calibration()):.2f}  (0 = relaxed, 1 = your frown)")


def main():
    p = argparse.ArgumentParser(description="Webcam frown detector")
    p.add_argument("--camera", type=int, default=None, help="camera index (default: the Mac's own camera, never an iPhone)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("calibrate").set_defaults(func=cmd_calibrate)

    r = sub.add_parser("run")
    r.add_argument("--show", action="store_true", help="preview window with live score")
    r.add_argument("--threshold", type=float, default=0.5, help="score that counts as frowning (0-1, default 0.5)")
    r.add_argument("--hold", type=float, default=5, help="seconds of frowning before an alert (default 5)")
    r.add_argument("--cooldown", type=float, default=180, help="minimum seconds between alert sounds (default 180)")
    r.add_argument("--popup", type=float, default=6, help="seconds to show the picture pop-up; 0 for a plain notification (default 6)")
    r.add_argument("--fps", type=float, default=5, help="frames checked per second (default 5)")
    r.set_defaults(func=cmd_run, peek=False)

    k = sub.add_parser("peek", help="live preview of your frown score, no alerts or logging")
    k.add_argument("--threshold", type=float, default=0.5)
    k.add_argument("--fps", type=float, default=10)
    k.set_defaults(func=cmd_run, peek=True, show=True, hold=5, cooldown=180)

    s = sub.add_parser("stats")
    s.add_argument("--text", action="store_true", help="print a table instead of opening the page")
    s.add_argument("--days", type=int, default=14)
    s.set_defaults(func=cmd_stats)

    sub.add_parser("last", help="open the most recent caught-frown snapshot").set_defaults(func=cmd_last)

    o = sub.add_parser("popup", help="switch the picture pop-up on or off")
    o.add_argument("state", choices=["on", "off"])
    o.set_defaults(func=lambda a: (set_popup(a.state == "on"), print(f"Pop-up {a.state}.")))

    t = sub.add_parser("test-image")
    t.add_argument("path")
    t.set_defaults(func=cmd_test_image)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
