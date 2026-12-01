#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Pinned release binaries. Destination is explicit: no implicit global install.
set -euo pipefail
tectonic_dest="${1:?usage: tools/install-tectonic.sh DESTINATION}"
case "$(uname -m)" in
  x86_64) tectonic_arch=x86_64; tectonic_sum=8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7 ;;
  aarch64|arm64) tectonic_arch=aarch64; tectonic_sum=b10954a95404f3ab2328d2fa59a5ebab8e657f893fab096f98be8db7c0c979b8 ;;
  *) echo 'Unsupported Tectonic architecture' >&2; exit 1 ;;
esac
if [ "$(uname -s)" != Linux ]; then
  echo 'This installer supplies Linux CI/container binaries. On other systems set TECTONIC to Tectonic 0.17.0.' >&2
  exit 1
fi
mkdir -p "$tectonic_dest"
tectonic_archive="$tectonic_dest/tectonic-0.17.0.tar.gz"
tectonic_url="https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-${tectonic_arch}-unknown-linux-musl.tar.gz"
if ! curl -fsSL --retry 3 "$tectonic_url" -o "$tectonic_archive"; then
  # Ask GitHub for a fresh redirect if an intermediary cached an expired asset URL.
  curl -fsSL --retry 3 "$tectonic_url?download=$(date +%s)" -o "$tectonic_archive"
fi
echo "$tectonic_sum  $tectonic_archive" | sha256sum --check
tar -xzf "$tectonic_archive" -C "$tectonic_dest" tectonic
rm "$tectonic_archive"
"$tectonic_dest/tectonic" --version
