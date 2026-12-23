#!/bin/bash
# Opened by Terminal at login (macOS login item). Terminal holds the camera permission,
# which a background launchd job can't get. Close this window or press Ctrl+C to stop.
cd "$(dirname "$0")"
sleep 10   # let the camera and network settle after login
exec ./frown run
