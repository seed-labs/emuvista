#!/bin/sh
# Keep partial bytes across CDN timeouts. The Dockerfile checks both digests.
set -eu
attempt=0
until curl -fsSL --http1.1 --connect-timeout 20 --speed-limit 1024 --speed-time 90 -C - -o "$1" "$2"; do
    attempt=$((attempt+1))
    [ "$attempt" -lt 20 ] || exit 1
    sleep 3
done
