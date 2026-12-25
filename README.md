# Civ6 Optimization Max

Steam Workshop packaging and release repository for **Civ6 Optimization Max** — an all-in-one, behavior-preserving native + SQL/Lua performance optimization suite for **Sid Meier's Civilization VI** (Steam 1.0.12.74, Gathering Storm, DX11 & DX12) on **Windows** and **Linux / Steam Deck / Proton**.

## Repository Structure

This repository pulls our two core forks as Git submodules and assembles a self-bootstrapping Steam Workshop mod:

- **`Civ6DllLoader`** (`https://github.com/amas127/Civ6DllLoader`) — Linux/Proton-hardened split-proxy `Civ6DllLoader` fork (`winmm.dll` thin KERNEL32-only proxy + `Civ6DllLoader.runtime.dll` + `GameCore_XP2_Shell_FinalRelease.dll` with split-proxy Workshop bootstrap and safe split-proxy self-update).
- **`civ6-perf-linux-patch`** (`https://github.com/amas127/civ6-perf-linux-patch`) — Modular 2-host native optimization suite (`Civ6PerfLinux_Global.dll` + `Civ6PerfLinux_GameCore.dll`) plus MIT SQL/Lua optimizations.

## How Workshop Auto-Install Works (Windows & Linux/Proton)

The packaged Workshop mod includes `Binaries/Win64/GameCore_XP2_Shell_FinalRelease.dll`, `Binaries/Win64/Civ6DllLoader.proxy.dll`, and `Binaries/Win64/Civ6DllLoader.runtime.dll`, wired via `Data/Civ6OptimizationMax_Config.sql`:

1. **Windows**: Subscribe → enable **Civ6 Optimization Max** → start or load a Gathering Storm game once → the shell installs **both** `Civ6DllLoader.runtime.dll` and thin `winmm.dll` into `Base/Binaries/Win64Steam/` and restarts once.
2. **Linux / Steam Deck / Proton**: Subscribe → add Steam Launch Options:
   ```text
   WINEDLLOVERRIDES="winmm=n,b" %command%
   ```
   → enable **Civ6 Optimization Max** → start or load a Gathering Storm game once → the shell automatically installs the split-proxy `winmm.dll` + `Civ6DllLoader.runtime.dll` straight from Steam Workshop → restart once. No manual downloads or file copying required.

## In-Game Optimization Menu UI

In the Civilization VI main menu, click **Optimization Menu** (`性能优化设置`, next to the top-right gear icon) to:
- Toggle any Global or GameCore module individually,
- Tune key parameters (`EOSThrottleMs`, `HybridPCoreAffinity`, `CompressionLevel`, `FastDeflate`, `BufferKiB`, `CacheSizeKiB`, `TransientPoolChunks`, `StreamReadAhead`, `Profiler`),
- Apply quick presets (**Recommended**, **Safe / Minimal**, **Disable All**) or reset to defaults.

Changes are written atomically to `Binaries/Win64/Plugins/Civ6PerfLinux.ini` (preserving comments), and the UI displays a persistent restart reminder until you restart Civilization VI.

## Uninstallation (Windows & Linux/Proton)

1. Open the main-menu **gear icon** (top-right) → click **Uninstall Loader** → click again to confirm.
   - This automatically removes both `winmm.dll` and `Civ6DllLoader.runtime.dll` from `Base/Binaries/Win64Steam/` (direct unlink on Linux/Proton; atomic rename to `*_Old.dll` on Windows) plus symbol caches.
2. Disable or unsubscribe from **Civ6 Optimization Max** (and any other `Civ6DllLoader` mods), then restart Civ 6.
3. *(Linux/Proton optional)* You can clear `WINEDLLOVERRIDES="winmm=n,b" %command%` from Steam Launch Options — though leaving it is also harmless because `n,b` falls back to Wine's builtin `winmm` once `winmm.dll` is removed.

## Building from Source (Linux Cross-Compile)

Prerequisites: `clang`, `clang++`, `llvm-readobj`, `llvm-objdump`, `x86_64-w64-mingw32-windres`, MinGW-w64 sysroot (`mingw64-gcc-c++`, `mingw64-winpthreads-static`), `cmake`, `ninja`, `python3`, and host `zlib` headers (for unit tests).

```bash
git clone --recursive https://github.com/amas127/civ6-optimization-max.git
cd civ6-optimization-max
./build.sh
```

`./build.sh` runs all 5 stages:
1. Cross-compiles `Civ6DllLoader` (`winmm.dll`, `Civ6DllLoader.runtime.dll`, `GameCore_XP2_Shell_FinalRelease.dll`).
2. Cross-compiles `civ6-perf-linux-patch` (`Civ6PerfLinux_Global.dll`, `Civ6PerfLinux_GameCore.dll`).
3. Builds and executes all native `ctest` unit & parity suites for `civ6-perf-linux-patch`.
4. Runs `Civ6DllLoader/tests/verify_arch.py` (SEH, thin proxy, synchronous entry trampoline, UI isolation, split-proxy bootstrap checks).
5. Runs `scripts/package_workshop.py` to emit:
   - `dist/Civ6OptimizationMax/` — ready-to-upload Steam Workshop mod directory (with release `Civ6PerfLinux.ini` setting `[Profiler] Enable=0`, validated `.modinfo`, `THIRD_PARTY_Civ6DllLoader.txt`, and `SHA256SUMS.txt`)
   - `dist/Civ6OptimizationMax-v<VERSION>.zip` — manual-install / GitHub Release archive
   - `dist/Civ6DllLoader-split-proxy-v<LOADER_VERSION>.zip` — standalone split-proxy loader archive
   - `dist/workshop_upload.vdf` — rendered SteamCMD Workshop upload manifest

## Publishing to Steam Workshop

### Via SteamCMD
1. Build the Workshop folder (`./build.sh`, optionally passing `--workshop-id <PUBLISHED_FILE_ID>` for updates).
2. Add a preview image (`preview.jpg` or `preview.png`) and set `"previewfile"` in `dist/workshop_upload.vdf` (or copy it to `workshop/upload.local.vdf`).
3. Upload:
   ```bash
   steamcmd +login <STEAM_USER> +workshop_build_item "$(pwd)/dist/workshop_upload.vdf" +quit
   ```
4. Paste `workshop/description_en.bbcode` / `workshop/description_zh.bbcode` into the Steam Workshop item page.

### Via Civ 6 Development Tools (ModBuddy)
Point a Workshop upload at `dist/Civ6OptimizationMax/`, which already contains `Civ6OptimizationMax.modinfo` and all referenced `<Files>`.

## License & Attribution

- `civ6-optimization-max` & `civ6-perf-linux-patch`: [MIT License](LICENSE) (includes SQL/Lua optimizations derived from [bingyang1132/civ6-performance](https://github.com/bingyang1132/civ6-performance)).
- Bundled `Civ6DllLoader` binaries: forked from [sociometry/Civ6DllLoader](https://github.com/sociometry/Civ6DllLoader) and subject to its upstream terms (see `mod/THIRD_PARTY_Civ6DllLoader.txt.in`).
