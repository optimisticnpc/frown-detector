"""Draws icon.png (1024x1024) for Frown Detector.app: a face with furrowed brows and red '11' lines.
Run with the tool's venv: ~/.venvs/frown-detector/bin/python make_icon.py
Then see README (App section) for turning it into the app icon."""
import cv2
import numpy as np

S = 1024
AA = cv2.LINE_AA
img = np.zeros((S, S, 4), np.uint8)

# rounded-square background with a vertical teal gradient (BGR)
top, bottom = np.array([190, 170, 40]), np.array([120, 95, 20])
for y in range(S):
    img[y, :, :3] = top + (bottom - top) * (y / S)
mask = np.zeros((S, S), np.uint8)
m, r = 90, 180
cv2.rectangle(mask, (m + r, m), (S - m - r, S - m), 255, -1)
cv2.rectangle(mask, (m, m + r), (S - m, S - m - r), 255, -1)
for cx, cy in [(m + r, m + r), (S - m - r, m + r), (m + r, S - m - r), (S - m - r, S - m - r)]:
    cv2.circle(mask, (cx, cy), r, 255, -1, AA)
img[:, :, 3] = mask

def draw(fn, *a, **k):
    """Draw on the colour channels only, then re-apply the rounded mask."""
    rgb = np.ascontiguousarray(img[:, :, :3])
    fn(rgb, *a, **k)
    img[:, :, :3] = rgb

c = (S // 2, S // 2 + 30)
draw(cv2.circle, c, 330, (150, 200, 250), -1, AA)              # face
draw(cv2.circle, c, 330, (60, 110, 170), 14, AA)               # outline

# brows angled down toward the middle (frowning)
brow = (45, 55, 75)
draw(cv2.line, (300, 400), (470, 470), brow, 40, AA)
draw(cv2.line, (724, 400), (554, 470), brow, 40, AA)
# the red "11" frown lines between them
red = (60, 60, 230)
draw(cv2.line, (492, 330), (492, 425), red, 22, AA)
draw(cv2.line, (532, 330), (532, 425), red, 22, AA)

# eyes and a flat, slightly tense mouth
for x in (395, 629):
    draw(cv2.circle, (x, 560), 34, brow, -1, AA)
draw(cv2.ellipse, (512, 760), (110, 40), 0, 200, 340, brow, 22, AA)

cv2.imwrite("icon.png", img)
print("wrote icon.png")
