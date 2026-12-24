#!/bin/zsh
# Build Ollama v0.40.17 with the LoopCD patch for Apple silicon, against Homebrew's prebuilt MLX.
# No Xcode needed (Command Line Tools are enough).   Usage: build/build.sh [OUT_DIR]   (default: ./ollama-loopcd)
set -euo pipefail
HERE=${0:A:h}
OUT=${1:-$PWD/ollama-loopcd}
VERSION=v0.40.17
brew list go >/dev/null 2>&1 || brew install go
brew list mlx-c >/dev/null 2>&1 || brew install mlx-c
SRC=$OUT/src
[[ -d $SRC ]] || git clone -q --depth 1 --branch $VERSION https://github.com/ollama/ollama.git $SRC
cd $SRC
git checkout -q -- . && git clean -fdq
git apply $HERE/patches/homebrew-ollama.patch   # from Homebrew's ollama formula (needed for the MLX-only build)
git apply $HERE/patches/loopcd.patch            # LoopCD-Logits for Inkling 2 (off unless INKLING_LOOPCD is set)
rm -rf app mlx/include/mlx/c
ln -s /opt/homebrew/opt/mlx-c/include/mlx/c mlx/include/mlx/c
export CGO_ENABLED=1 SDKROOT=$(xcrun --show-sdk-path)
go generate -tags=mlx ./mlx >/dev/null
mkdir -p $OUT/lib/ollama/mlx_metal_v3
ln -sf /opt/homebrew/opt/mlx-c/lib/libmlxc.dylib $OUT/lib/ollama/mlx_metal_v3/libmlxc.dylib
go build -tags=mlx -trimpath \
  -ldflags "-X github.com/ollama/ollama/version.Version=${VERSION#v}-loopcd -X github.com/ollama/ollama/server.mode=release -extldflags '-Wl,-rpath,/opt/homebrew/opt/mlx-c/lib'" \
  -o $OUT/ollama . 2>&1 | grep -v "warning" || true
$OUT/ollama --version
