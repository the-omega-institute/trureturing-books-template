#!/usr/bin/env bash
set -euo pipefail

key=$(python3 tools/container/prepare.py --image-key)
image=ghcr.io/the-omega-institute/trureturing-books-toolchain
if manifest=$(docker buildx imagetools inspect "$image:inputs-$key"); then
  digest=$(awk '$1 == "Digest:" {print $2; exit}' <<< "$manifest")
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
  printf 'container={"image":"%s@%s","options":"--init --ipc=host"}\n' "$image" "$digest" >> "$GITHUB_OUTPUT"
else
  echo "Using native setup for image inputs $key"
fi
