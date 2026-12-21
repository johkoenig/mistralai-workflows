#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

# Installs the ODF font coverage of the worker image that is not a plain apt package
# (issue #197). Runs in the workflows/development stages of Dockerfile.worker as root.
#
# Tier 1 (always): the pinned Selawik release (SIL OFL 1.1, metric-compatible with
# Segoe UI) downloaded by sha256 - no Debian package exists for it.
#
# Tier 2 (only with build flag ACCEPT_MS_CORE_FONTS_EULA=true): the MS Core Fonts via
# ttf-mscorefonts-installer (contrib). The flag name carries the acceptance itself:
# setting it to true is the operator's declaration that they personally accept the MS
# Core Fonts EULA (https://corefonts.sourceforge.net/eula.htm) and take responsibility
# for its conditions - in particular no profitable or product distribution of the
# fonts or of an image containing them, and no modification beyond document
# subsetting. The installer prompts for the same acceptance during the build.
# Fail-closed: with the flag at its default false the image contains only the free
# Tier 1 fonts and stays fully redistributable; flag-enabled images are private to
# the operator's deployment and must never be pushed to a public registry.
set -eu

selawik_url="https://github.com/microsoft/Selawik/releases/download/1.01/Selawik_Release.zip"
selawik_sha256="3f62c51e05e3b5a1e6241cf92a371f0be2ea1183aa87b30718bbd40832a8d423"

python3 - "$selawik_url" "$selawik_sha256" <<'PY'
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

url, expected = sys.argv[1], sys.argv[2]
with urllib.request.urlopen(url, timeout=120) as response:
    data = response.read()
digest = hashlib.sha256(data).hexdigest()
if digest != expected:
    raise SystemExit(f"Selawik release checksum mismatch: {digest} != {expected}")
target = "/usr/share/fonts/truetype/selawik"
os.makedirs(target, exist_ok=True)
with zipfile.ZipFile(io.BytesIO(data)) as archive:
    for name in archive.namelist():
        if name.lower().endswith(".ttf"):
            with archive.open(name) as src, open(
                os.path.join(target, os.path.basename(name)), "wb"
            ) as dst:
                dst.write(src.read())
PY
fc-cache -f

case "${ACCEPT_MS_CORE_FONTS_EULA:-false}" in
  true)
    sed -i 's/^Components: main$/Components: main contrib/' /etc/apt/sources.list.d/debian.sources
    apt-get update
    echo "ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true" \
      | debconf-set-selections
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ttf-mscorefonts-installer
    fc-cache -f
    ;;
  false)
    ;;
  *)
    echo "ACCEPT_MS_CORE_FONTS_EULA must be exactly 'true' or 'false' (fail-closed)" >&2
    exit 1
    ;;
esac
