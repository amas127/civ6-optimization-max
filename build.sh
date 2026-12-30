#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLCHAIN="${ROOT_DIR}/cmake/toolchain-mingw64-clang.cmake"
LOADER_DIR="${ROOT_DIR}/Civ6DllLoader"
PATCH_DIR="${ROOT_DIR}/civ6-perf-linux-patch"
CATCH2_DIR="${ROOT_DIR}/third-party/Catch2"
BUILD_LOADER="${ROOT_DIR}/build/Civ6DllLoader"
BUILD_LOADER_TOOLS="${ROOT_DIR}/build/Civ6DllLoader-tools"
BUILD_PATCH="${ROOT_DIR}/build/civ6-perf-linux-patch"
BUILD_PATCH_TESTS="${ROOT_DIR}/build/civ6-perf-linux-patch-tests"
DIST_DIR="${ROOT_DIR}/dist"

if [[ ! -f "${LOADER_DIR}/CMakeLists.txt" || ! -f "${PATCH_DIR}/CMakeLists.txt" || ! -f "${CATCH2_DIR}/CMakeLists.txt" ]]; then
    echo "ERROR: submodules not initialized. Run: git submodule update --init --recursive" >&2
    exit 1
fi

echo "==> [1/6] Building Civ6DllLoader (thin winmm.dll proxy + runtime + shell) for Windows x64"
cmake -S "${LOADER_DIR}" -B "${BUILD_LOADER}" -G Ninja \
    -DCMAKE_TOOLCHAIN_FILE="${TOOLCHAIN}"
ninja -C "${BUILD_LOADER}"

echo "==> [2/6] Building native host Civ6DllLoader CLI tools (buildcalc, hash_selfcheck, lzma_selftest)"
cmake -S "${LOADER_DIR}" -B "${BUILD_LOADER_TOOLS}" -G Ninja \
    -DCIV6_BUILD_LOADER=OFF \
    -DCIV6_BUILD_TOOLS=ON
ninja -C "${BUILD_LOADER_TOOLS}"

echo "==> [3/6] Building civ6-perf-linux-patch (Global + GameCore hosts, release defaults) for Windows x64"
cmake -S "${PATCH_DIR}" -B "${BUILD_PATCH}" -G Ninja \
    -DCMAKE_TOOLCHAIN_FILE="${TOOLCHAIN}" \
    -DCIV6_LOADER_SDK_DIR="${LOADER_DIR}/common" \
    -DCIV6_PERF_INCLUDE_LUA_SQL=ON \
    -DCIV6_PERF_DEV_BUILD=OFF
ninja -C "${BUILD_PATCH}"

echo "==> [4/6] Building & running native unit tests for civ6-perf-linux-patch"
cmake -S "${PATCH_DIR}" -B "${BUILD_PATCH_TESTS}" -G Ninja \
    -DCIV6_PERF_CATCH2_DIR="${CATCH2_DIR}"
ninja -C "${BUILD_PATCH_TESTS}"
ctest --test-dir "${BUILD_PATCH_TESTS}" --output-on-failure

echo "==> [5/6] Running Civ6DllLoader architectural & tool verification gate"
python3 "${LOADER_DIR}/tests/verify_arch.py" \
    --build-dir "${BUILD_LOADER}" \
    --tools-build-dir "${BUILD_LOADER_TOOLS}"

echo "==> [6/6] Packaging Steam Workshop mod & release archives into dist/"
python3 "${ROOT_DIR}/scripts/package_workshop.py" \
    --root "${ROOT_DIR}" \
    --build-loader "${BUILD_LOADER}" \
    --build-patch "${BUILD_PATCH}" \
    --dist "${DIST_DIR}" \
    "$@"

echo ""
echo "==> Done! Workshop upload directory: ${DIST_DIR}/Civ6OptimizationMax"
