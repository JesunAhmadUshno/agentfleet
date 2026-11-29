#!/bin/sh
# Fetch the official SPIRE release, verify its SHA256 against the
# published sum file, and extract it. Nothing is installed into
# system paths: everything lands under the target directory given
# as $1 (default: ./spire-dist). This is the exact route the v6
# evidence run took (AUDIT.md records versions and hashes).
set -eu
VERSION="${SPIRE_VERSION:-1.16.0}"
TARGET="${1:-./spire-dist}"
ASSET="spire-${VERSION}-linux-amd64-musl.tar.gz"
BASE="https://github.com/spiffe/spire/releases/download/v${VERSION}"
mkdir -p "$TARGET"
cd "$TARGET"
if [ ! -f "$ASSET" ]; then
  curl -sL -o "$ASSET" "$BASE/$ASSET"
  curl -sL -o "spire-${VERSION}-linux-amd64-musl_sha256sum.txt" \
    "$BASE/spire-${VERSION}-linux-amd64-musl_sha256sum.txt"
fi
# sha256sum -c prints OK only when the tarball matches the published sum
sha256sum -c "spire-${VERSION}-linux-amd64-musl_sha256sum.txt"
tar xzf "$ASSET"
echo "SPIRE $VERSION ready under $TARGET/spire-$VERSION/bin"
