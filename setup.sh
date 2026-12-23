#!/bin/bash
# Creates the Python environment and downloads the face model. Safe to run again.
set -e
cd "$(dirname "$0")"
command -v uv >/dev/null || { echo "Install uv first: brew install uv"; exit 1; }
VENV="$HOME/.venvs/frown-detector"
STATE="$HOME/.frown-detector"
[ -x "$VENV/bin/python" ] || uv venv --python 3.12 "$VENV"
uv pip install --python "$VENV/bin/python" -r requirements.txt
mkdir -p "$STATE"
if [ ! -f "$STATE/face_landmarker.task" ]; then
  curl -fL -o "$STATE/face_landmarker.task.part" https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
  mv "$STATE/face_landmarker.task.part" "$STATE/face_landmarker.task"
fi
echo "Ready. Try: ./frown run --show"
