#!/bin/bash
# Double-click (or Spotlight "peek-frown") to see your live frown score.
# The background detector keeps running; this window only shows the score. Press q to close.
cd "$(dirname "$0")"
./frown peek
