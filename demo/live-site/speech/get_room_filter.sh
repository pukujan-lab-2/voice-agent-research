#!/usr/bin/env bash
# Puts the room filter's files where the speech server looks for them (docs/voice-room-filter.md): the speaker model and Hush's
# model, each fetched once and checked against its pinned checksum, and Hush's library built from its source at the pinned
# commit when Rust (cargo 1.85 or newer) is installed. Without cargo the server still starts: clean=1 passes audio through and
# says so in its log, and embed=1 works.
#
#   demo/live-site/speech/get_room_filter.sh            then restart the speech server (its log says "hush on", "voice match on")
#
# Safe to run again: a file already there with the right checksum is kept.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
MODELS="$HERE/models"
CACHE="${ACS_CACHE_DIR:-$HOME/.cache/acs}/deps/hush-src"
PY="${PY:-$HERE/.venv/bin/python}"  # the speech server's own Python (numpy); the pins are read from hush.py and voiceprint.py
[ -x "$PY" ] || PY=python3
pin() { "$PY" -c "import sys; sys.path.insert(0, '$HERE'); import $1; print($1.$2)"; }

sha() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }  # Linux or macOS

fetch() {  # url sha256 path
  if [ -f "$3" ] && [ "$(sha "$3")" = "$2" ]; then echo "have $(basename "$3")"; return; fi
  mkdir -p "$(dirname "$3")"
  curl -fsSL -o "$3.part" "$1"
  got="$(sha "$3.part")"
  if [ "$got" != "$2" ]; then rm -f "$3.part"; echo "$(basename "$3"): checksum $got is not the pinned $2" >&2; exit 1; fi
  mv "$3.part" "$3"
  echo "got $(basename "$3")"
}

fetch "$(pin voiceprint MODEL_URL)" "$(pin voiceprint MODEL_SHA256)" "$MODELS/voice-match/$(pin voiceprint MODEL_FILE)"
fetch "$(pin hush MODEL_URL)" "$(pin hush MODEL_SHA256)" "$MODELS/hush/hush.tar.gz"

case "$(uname -s)" in Darwin) ext=dylib ;; MINGW*|MSYS*|CYGWIN*) ext=dll ;; *) ext=so ;; esac
lib="$MODELS/hush/libweya_nc.$ext"
if [ -f "$lib" ]; then echo "have $(basename "$lib")"; exit 0; fi
if ! command -v cargo >/dev/null; then echo "no cargo: Hush's library is not built here, so clean=1 passes audio through"; exit 0; fi
commit="$(pin hush HUSH_COMMIT)"
[ -d "$CACHE/.git" ] || GIT_LFS_SKIP_SMUDGE=1 git clone -q --filter=blob:none https://github.com/pulp-vision/Hush.git "$CACHE"
git -C "$CACHE" fetch -q origin && git -C "$CACHE" checkout -q "$commit"
# Thin LTO in a few jobs builds the same library as Hush's fat-LTO profile with far less memory (design-bakery's Dockerfile).
(cd "$CACHE/native/weya_nc_build/weya_nc" && CARGO_PROFILE_RELEASE_LTO=thin CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_BUILD_JOBS=4 \
  cargo build --release --locked)
cp "$CACHE/native/weya_nc_build/weya_nc/target/release/libweya_nc.$ext" "$lib"
echo "built $(basename "$lib") from Hush $commit"
