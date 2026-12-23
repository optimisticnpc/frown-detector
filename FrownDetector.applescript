-- Source for ~/Applications/Frown Detector.app. Build it with ./build_app.sh,
-- which fills in the folder this code lives in.
-- Opens the live peek window, and starts the background detector if it isn't running.
-- Both run inside Terminal because Terminal holds the camera permission.

set toolDir to "__TOOL_DIR__"
set q to quoted form of toolDir

set detectorRunning to (do shell script "pgrep -f 'frown_detector[.]py run' >/dev/null && echo yes || echo no") is "yes"
-- A peek window that's already open may be hidden behind others: close it and open a fresh one,
-- which raises itself to the front.
do shell script "pkill -INT -f 'frown_detector[.]py peek'; sleep 1; true"

tell application "Terminal"
	try -- tidy up finished windows from earlier peeks
		close (every window whose busy is false and name contains "Frown peek")
	end try
	if not detectorRunning then
		set w1 to do script "cd " & q & " && ./frown run"
		delay 0.5
		try
			set miniaturized of (first window whose tabs contains w1) to true
		end try
	end if
	set w2 to do script "cd " & q & " && ./frown peek; exit"
	set custom title of w2 to "Frown peek"
	delay 0.5
	try
		set miniaturized of (first window whose tabs contains w2) to true
	end try
end tell
