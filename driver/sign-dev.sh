#!/bin/bash
# Phase A dev signing: ad-hoc sign the dext (inside-out) and the container app,
# embedding the entitlements. Xcode refuses ad-hoc signing against the DriverKit
# SDK, so this runs after `xcodebuild ... CODE_SIGNING_ALLOWED=NO`-style builds.
#
# Usage: ./sign-dev.sh [path-to-WolverineApp.app]
set -euo pipefail

cd "$(dirname "$0")"

APP="${1:-}"
if [[ -z "$APP" ]]; then
    BUILD_DIR=$(xcodebuild -project OpenWolverine.xcodeproj -scheme WolverineApp \
        -configuration Debug -showBuildSettings 2>/dev/null |
        awk '/ BUILT_PRODUCTS_DIR =/{print $3; exit}')
    APP="$BUILD_DIR/WolverineApp.app"
fi

DEXT="$APP/Contents/Library/SystemExtensions/com.openwolverine.WolverineApp.WolverineDriver.dext"

[[ -d "$APP" ]]  || { echo "app not found: $APP" >&2; exit 1; }
[[ -d "$DEXT" ]] || { echo "dext not embedded at: $DEXT" >&2; exit 1; }

codesign --force --sign - \
    --entitlements WolverineDriver/WolverineDriver.entitlements \
    "$DEXT"
codesign --force --sign - \
    --entitlements WolverineApp/WolverineApp.entitlements \
    "$APP"

echo "signed (ad-hoc):"
codesign -dv "$DEXT" 2>&1 | grep -E "^(Identifier|Signature)" || true
codesign -dv "$APP"  2>&1 | grep -E "^(Identifier|Signature)" || true
echo "$APP"
