#!/usr/bin/env bash
# Only for a disposable GitHub-hosted Intel macOS runner.
set -euo pipefail
[[ "${HOST_TYPE:-}" == github-hosted && "${RUNNER_OS:-}" == macOS && "${RUNNER_ARCH:-}" == X64 ]]
[[ "$(uname -m)" == x86_64 && "$(brew --prefix)" == /usr/local ]]
dir=$(mktemp -d "$RUNNER_TEMP/txs-intel.XXXXXX")
cd "$dir"
cat > SHA256SUMS <<'SUMS'
770adb24b675b8868a812de2d85331eb45faf644dd9f533bb886f6a3d719623e  QtBase-6.12.0-Darwin.tar.xz
2e0ba28684380eced95ea5800b7ceb21ee89555e89d68cc80ed673be0887dc64  QtSvg-6.12.0-Darwin.tar.xz
52b0e4df52e88184f23e099587bd71e1187ccc7af104424ce134562697ca1b88  Qt5Compat-6.12.0-Darwin.tar.xz
2896cb3e1ece49d65305169ce7f78e82f3ce04381568bc6ab73b3b91042fb6e3  QtTools-6.12.0-Darwin.tar.xz
ee9c85174b44745f5baaf2ee9072e457240660bbeecc85915c3b6a28d64744de  QtDeclarative-6.12.0-Darwin.tar.xz
11eaeae2be9f43a71d3842abbf6d1ceb116887b9e5a3021935cdafefdbdc8ce8  poppler-26.10.0-Darwin.tar.xz
5ee39c9d74dc9e52afcf6e7263f9cbb90f8c4d53f56fd52445f3eb4d4ac690a3  QuaZip-1.5-Darwin.tar.xz
SUMS
while read -r digest archive; do
  curl --fail --location --retry 3 -o "$archive" "https://github.com/sunderme/homebrew-qt6-modules/releases/download/6.12.0/$archive"
done < SHA256SUMS
shasum -a 256 -c SHA256SUMS
while read -r digest archive; do
  case "$archive" in
    QtBase-*) sudo tar xf "$archive" -C /usr/local ;;
    Qt*) sudo tar xf "$archive" -C /usr/local/QtBase-6.12.0-Darwin --strip-components=1 ;;
    *) sudo tar xf "$archive" -C /usr/local --strip-components=1 ;;
  esac
done < SHA256SUMS
# Move only the image's existing Python framework shims into the temporary
# runner directory. Leave Homebrew and unrelated installations untouched.
mkdir framework-shims
for path in /usr/local/bin/{idle3.15,pip3.15,pydoc3.15,python3.15,python3.15-config}; do
  if [[ -L "$path" && "$(readlink "$path")" == "/Library/Frameworks/Python.framework/Versions/3.15/bin/${path##*/}" ]]; then
    mv "$path" framework-shims/
  fi
done
brew install --quiet cairo fontconfig freetype gettext jpeg libpng libtiff little-cms2 openjpeg ninja pkg-config
test -x /usr/local/QtBase-6.12.0-Darwin/bin/qt-cmake
