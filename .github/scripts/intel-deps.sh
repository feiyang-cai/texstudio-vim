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
# The Intel image has the other libraries and build tools. Asking brew for
# them upgrades Cairo and rebuilds Python. Only supply missing codec ABIs.
for tool in cmake ninja pkg-config; do command -v "$tool"; done
opt=/usr/local/opt
fetch() {
  curl --fail --location --retry 3 -o "$1" "$2"
  printf '%s  %s\n' "$3" "$1" | shasum -a 256 -c -
}
# mkdir without -p refuses to write through an existing keg or symlink.
if [[ ! -f "$opt/openjpeg/lib/libopenjp2.7.dylib" ]]; then
  repo=https://github.com/uclouvain/openjpeg
  fetch openjpeg.tar.gz "$repo/archive/refs/tags/v2.5.4.tar.gz" \
    a695fbe19c0165f295a8531b1e4e855cd94d0875d2f88ec4b61080677e27188a
  tar xf openjpeg.tar.gz
  # Match Homebrew 2.5.4_1 backports for OSV-2025-219 and CVE-2026-6192.
  while read -r commit digest; do
    fetch fix.patch "$repo/commit/$commit.patch?full_index=1" "$digest"
    patch -d openjpeg-2.5.4 -p1 < fix.patch
  done <<'PATCHES'
91d08b11a72764f6d199f32fa0c1b1abd4edc2ad 40648d63bfbb0f6c3a41cb9425ac48c396772c3527fff4b2979b07f42aaea6b8
839936aa33eb8899bbbd80fda02796bb65068951 d06af7a5e1681bb602e71bc1724718ff07f49aace9d841164658d72b1cfe7d5d
PATCHES
  mkdir "$opt/openjpeg"
  cmake -S openjpeg-2.5.4 -B codec-build -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$opt/openjpeg" -DCMAKE_INSTALL_NAME_DIR="$opt/openjpeg/lib" \
    -DBUILD_CODEC=OFF -DBUILD_DOC=OFF -DBUILD_SHARED_LIBS=ON -DBUILD_STATIC_LIBS=OFF
  cmake --build codec-build --parallel 3
  cmake --install codec-build
fi
test -f "$opt/jpeg-turbo/lib/libjpeg.8.dylib"
test -f "$opt/openjpeg/lib/libopenjp2.7.dylib"
echo "PKG_CONFIG_PATH=$opt/openjpeg/lib/pkgconfig:$opt/jpeg-turbo/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" >> "$GITHUB_ENV"
test -x /usr/local/QtBase-6.12.0-Darwin/bin/qt-cmake
