# Frown detector

A small macOS tool that watches your webcam and gives you a gentle nudge when you hold a frown for a few seconds, so you can relax your face.

- **Private:** everything runs on your Mac and no images are sent anywhere. The only images kept are snapshots of caught frowns, in `~/.frown-detector/catches/` (the last 300).
- **Quick look:** each time it catches a frown, a close-up of your face pops up in the top-right corner for 6 seconds. Click it to open the detector window, or the X (or anywhere else on the screen) to close it. It doesn't take focus from what you're doing.
- **Live preview:** see your score, look back at what it caught, and mark mistakes as "Not a frown".
- **Stats page:** frowns per day, by hour, and per hour watched.
- **Camera off when you're away:** it lets go of the camera when the screen locks or sleeps, or nobody's there.

## Set up

You need a Mac with a camera and [uv](https://docs.astral.sh/uv/) (`brew install uv`).

```bash
git clone https://github.com/optimisticnpc/frown-detector.git
cd frown-detector
./setup.sh             # Python environment in ~/.venvs/frown-detector, plus the face model
./frown run --show     # allow camera access when macOS asks; q to quit
./build_app.sh         # optional: makes ~/Applications/Frown Detector.app
```

## Use

```bash
./frown run            # normal use: alerts and logging, Ctrl+C to stop
./frown peek           # live preview while the background detector keeps running
./frown stats          # open the stats page (--text prints a plain table)
./frown last           # open the most recent caught-frown snapshot
./frown calibrate      # optional: tune to your own relaxed and frowning face
```

To check your score any time, double-click `peek-frown.command`, or type "peek-frown" in Spotlight. It opens a window that comes to the front. Close it with **Cmd+W**, **q** or the red button, not by minimising: a minimised OpenCV window can't be brought back on macOS. Reopen it from the app. Peek doesn't alert or log, so the background detector's counts stay accurate.

In peek:
- **Pop-up: on/off** switches the close-up pop-up. Its "frown strength" is where you are between your relaxed face (0%) and a clear frown (100%); 50% counts as frowning. Peek shows the same number as 0 to 1.
- The picture is mirrored, like a video call. Saved photos aren't, so they look flipped next to it when opened full size.
- The top right shows the last caught frown and today's count. **<** and **>** step through older and newer catches. Click the photo to see them full size in Preview.
- **Not a frown** takes the catch on display out of the count and `frown stats`, and moves the photo to `~/.frown-detector/not-frowns/`. **Undo** puts the last one back. Marking corrects the record; it doesn't retrain the detector.
- **I'm relaxed** and **I'm frowning** are optional tuning: click one while making that face. The baseline is the median of your last 5 labels of each kind, and the background detector reloads it within 5 seconds. A label is refused if the two faces would read too alike.

The **Stats** button opens the stats page: today's totals, frowns per day, frowns by hour and the photos behind them. It's a local file, `~/.frown-detector/stats.html`, rebuilt each time you open it (`stats_page.py`). Frowns per hour uses the time your brows were in view, kept in `watch.json`. If you change how detection works, put the date (`YYYY-MM-DD`) in `~/.frown-detector/reliable-from.txt` and earlier days are shown paler, as not comparable.

The first run asks for camera access for your terminal app. If it doesn't, allow it in System Settings > Privacy & Security > Camera.

It always uses the Mac's own camera, or a plugged-in webcam if there isn't one, and never an iPhone. If the picture stops, it shows "Waiting for the camera..." and reopens the camera every few seconds.

The camera (and its green light) switches off when the screen sleeps or locks, or after 2 minutes with no face in view and no keyboard or mouse input. It comes back on with the next input once the Mac is unlocked. While you're at the Mac it stays on, because that's when it's watching.

## Start at login

Add `start-frown.command` in System Settings > General > Login Items. At login, Terminal opens a window, waits 10 seconds, then runs `./frown run`. Close that window or press Ctrl+C to stop it for the session. It runs through Terminal and not as a background launchd job because Terminal holds the camera permission. A background process can't get one.

The pop-up replaces macOS notifications. It ignores Do Not Disturb, and people may see it while you share your screen. Switch it off with the **Pop-up** button in peek or `./frown popup off`; it applies straight away. You then get a plain notification instead, listed under **Script Editor** in System Settings > Notifications.

To turn it off, remove `start-frown.command` from Login Items, or run:
`osascript -e 'tell application "System Events" to delete login item "start-frown.command"'`

## Tuning (`./frown run --help`)

- `--threshold 0.5`: score that counts as frowning. 0 is your relaxed face and 1 is your calibrated frown. Lower it to catch lighter frowns.
- `--hold 5`: how many seconds a frown must last before an alert.
- `--cooldown 180`: minimum gap between alert sounds, in seconds. The pop-up appears for every caught frown.
- `--popup 6`: seconds the pop-up stays.
- `--fps 5`: frames checked per second. Lower it to save battery.

## How it works

MediaPipe finds the face. The detector then takes the patch of skin between the brows, levels and scales it, and measures how much brightness varies from left to right. Vertical frown lines make that number go up. It's smoothed, and a frown alerts and is logged once it lasts `hold` seconds. The photo saved is the clearest frame of that frown.

- Defaults: relaxed 1.0, frown 3.0, so the alert line is 2.0. They come from 31 photos of one person: the 7 real frowns read 2.4-4.4 and front-facing non-frowns read 1.6 or less. That's a small test, and the defaults were chosen on the same photos, so calibrate if it misjudges you.
- With the head turned well to the side it can't see between the brows, so it doesn't score.
- Hair hanging between the brows, harsh side light, a hand on your face or lines that show at rest could look like a frown.
- MediaPipe's own `browDown` score was used first and dropped. It read near zero on real frowns at the screen, and high when looking down.

## Files

- Code: `frown_detector.py`, plus the `frown` launcher.
- Python environment: `~/.venvs/frown-detector`, made by `setup.sh` from `requirements.txt`.
- State, in `~/.frown-detector/`: the face model, `calibration.json`, `episodes.csv`, `watch.json` and the photos. Delete the folder to remove everything it has saved.

## App

`~/Applications/Frown Detector.app`: find it in Spotlight or Launchpad, or drag it to the Dock. Each time you open it, it opens a fresh peek window that comes to the front, replacing any peek window hidden behind others. It also starts the background detector if that isn't running. Both run in minimised Terminal windows, because Terminal holds the camera permission.

Build it with `./build_app.sh`, and again if you move this folder or change `FrownDetector.applescript` or the icon. The icon is `icon.png`, drawn by `make_icon.py`.

## Licence

[MIT](LICENSE). The face model is Google's [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker), downloaded separately by `setup.sh` under its own licence.
