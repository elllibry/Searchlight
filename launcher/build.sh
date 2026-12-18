#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
temp=$(mktemp -d)
dest="$temp/Searchlight.app/Contents"
mkdir -p "$dest/MacOS" "$dest/Resources" "$temp/Searchlight.iconset"
cp launcher/Info.plist "$dest/"
swiftc -module-cache-path "$temp/cache" launcher/main.swift -o "$dest/MacOS/Searchlight"
swiftc -module-cache-path "$temp/cache" launcher/icon.swift -o "$temp/icon"
"$temp/icon" "$temp/Searchlight.iconset"
iconutil -c icns "$temp/Searchlight.iconset" -o "$dest/Resources/Searchlight.icns"
codesign --force --sign - "$temp/Searchlight.app"
codesign --verify --strict "$temp/Searchlight.app"
ditto "$temp/Searchlight.app" Searchlight.app
codesign --verify Searchlight.app
