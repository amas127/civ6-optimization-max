# Civ6 Optimization Max

Steam Workshop packaging and release repository for **Civ6 Optimization Max** ([Steam Workshop #3862755754](https://steamcommunity.com/sharedfiles/filedetails/?id=3862755754)) — an all-in-one, behavior-preserving native + SQL/Lua performance optimization suite for **Sid Meier's Civilization VI** (Steam 1.0.12.74, Gathering Storm, DX11 & DX12) on **Windows** and **Linux / Steam Deck / Proton**.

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

`./build.sh` runs all 6 stages:
1. Cross-compiles `Civ6DllLoader` (`winmm.dll`, `Civ6DllLoader.runtime.dll`, `GameCore_XP2_Shell_FinalRelease.dll`), compiling AsmJit and MinHook from source.
2. Builds native Linux `Civ6DllLoader` CLI tools (`buildcalc`, `hash_selfcheck`, `lzma_selftest`).
3. Cross-compiles `civ6-perf-linux-patch` (`Civ6PerfLinux_Global.dll`, `Civ6PerfLinux_GameCore.dll`).
4. Builds and executes all native `ctest` unit & parity suites for `civ6-perf-linux-patch`.
5. Runs `Civ6DllLoader/tests/verify_arch.py` (SEH, thin proxy, synchronous entry trampoline, UI isolation, split-proxy bootstrap, native CLI tool & `rva_to_symbol.py` smoke tests).
6. Runs `scripts/package_workshop.py` to emit:
   - `dist/Civ6OptimizationMax/` — ready-to-upload Steam Workshop mod directory (with release `Civ6PerfLinux.ini` setting `[Profiler] Enable=0`, validated `.modinfo`, `THIRD_PARTY_Civ6DllLoader.txt`, and `SHA256SUMS.txt`)
   - `dist/Civ6OptimizationMax-v<VERSION>.zip` — manual-install / GitHub Release archive
   - `dist/Civ6DllLoader-split-proxy-v<LOADER_VERSION>.zip` — standalone split-proxy loader archive
   - `dist/workshop_upload.vdf` — rendered SteamCMD Workshop upload manifest

## Publishing to Steam Workshop

Official Workshop item: **https://steamcommunity.com/sharedfiles/filedetails/?id=3862755754**

### Via `scripts/publish_workshop.py` (Recommended on Linux)
Civilization VI (`289070`) has **0 bytes** of Steam Cloud quota, whereas Civ 6 Development Tools (`404350`) has **1 GB** of Cloud quota. Standard Civ 6 Workshop mods must therefore be created and updated with `creator_app_id = 404350` → `consumer_app_id = 289070`. `scripts/publish_workshop.py` calls Steamworks' Flat C `ISteamUGC` API directly through your running, logged-in Steam desktop client (supporting content, preview images, tags, and localized BBCode descriptions without kicking your desktop session offline).

1. Build & stage the Workshop folder (`./build.sh`).
2. Make sure the **Steam desktop client** is running and logged in (do not run `steamcmd` concurrently on the same account).
3. Push a new release update to Workshop item `3862755754`:
   ```bash
   python3 scripts/publish_workshop.py \
     --content-folder dist/Civ6OptimizationMax \
     --changenote "v$(cat VERSION)"
   ```
   Optional metadata updates (add `--dry-run` to preview without calling Steam):
   - Update preview image: `--preview workshop/preview.jpg`
   - Update tags: `--tags "Utility,UI,Expansion: Gathering Storm"`
   - Update English / Simplified Chinese descriptions:
     ```bash
     python3 scripts/publish_workshop.py --language english --description-file workshop/description_en.bbcode --changenote "Update EN description"
     python3 scripts/publish_workshop.py --language schinese --title "文明6极致性能优化 (Civ6 Optimization Max)" --description-file workshop/description_zh.bbcode --changenote "Add ZH description"
     ```
   - Create a brand-new item (private): pass `--create --visibility 2` along with `--title`, `--description-file`, `--content-folder`, and `--preview`.

### Via SteamCMD (Content-only fallback)
SteamCMD only accepts a single `appid`, so it **cannot** upload preview images for Civ 6 (`289070`). Use `dist/workshop_upload.vdf` (rendered without `previewfile` or `description` so it won't fail or overwrite the BBCode page) only for content-only updates to an existing `404350`-created item:
```bash
steamcmd +login <STEAM_USER> +workshop_build_item "$(pwd)/dist/workshop_upload.vdf" +quit
```

### Via Civ 6 Development Tools (Windows / ModBuddy)
Point a Workshop upload at `dist/Civ6OptimizationMax/`, which already contains `Civ6OptimizationMax.modinfo` and all referenced `<Files>`.

## License & Attribution

- `civ6-optimization-max` & `civ6-perf-linux-patch`: [MIT License](LICENSE) (includes SQL/Lua optimizations and foundational native code/targets adapted for `SyncFix`, `SaveList`, `ModQuery`, `PlotScan`, `GreatWorks`, and `BuildingYields` from [bingyang1132/civ6-performance](https://github.com/bingyang1132/civ6-performance)).
- Bundled `Civ6DllLoader` binaries: forked from [sociometry/Civ6DllLoader](https://github.com/sociometry/Civ6DllLoader) and subject to its upstream terms (see `mod/THIRD_PARTY_Civ6DllLoader.txt.in`).
