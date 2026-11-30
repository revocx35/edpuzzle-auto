#!/bin/sh
# Prepare the persistent Firefox profile, then hand over to supervisord.
set -eu

PROFILE=/data/firefox/profile
mkdir -p "$PROFILE" /data/firefox/home /data/shots
chmod 700 "$PROFILE"

# Our own prefs, refreshed on every start so an upgrade cannot leave stale ones.
install -m 600 /opt/edpuzzle/user.js "$PROFILE/user.js"

# The bundled extension, installed into the profile directly (ESR only checks
# signatures for store installs when xpinstall.signatures.required is false).
mkdir -p "$PROFILE/extensions"
install -m 600 /opt/edpuzzle/ext/edpuzzle_ai.xpi \
    "$PROFILE/extensions/edpuzzle-ai@revocx.dev.xpi"

# Keep the profile from being treated as a stale lock after a hard container stop.
rm -f "$PROFILE/lock" "$PROFILE/.parentlock" 2>/dev/null || true

echo "[entrypoint] profile ready at $PROFILE"
exec "$@"
