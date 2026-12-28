Civ6 Optimization Max
=====================

All-in-one native + SQL/Lua performance suite for Sid Meier's Civilization VI
(Steam 1.0.12.74, Gathering Storm, DX11 & DX12, Windows & Linux/Proton).

AffectsSavedGames=0: saves do not depend on this mod and stay 100% vanilla-compatible.

Installation
------------
Windows:
  1. Subscribe to Civ6 Optimization Max on Steam Workshop (or extract this folder
     into Documents\My Games\Sid Meier's Civilization VI\Mods\).
  2. Enable "Civ6 Optimization Max" in Additional Content -> Mods
     (disable Civ6 Performance Full/Compatible if installed).
  3. Start or load any Gathering Storm game once. The bundled thin shell will
     automatically install BOTH Civ6DllLoader.runtime.dll and thin winmm.dll into
     Base\Binaries\Win64Steam\ and ask to restart once.
  4. On restart, verify the gear icon appears in the top-right corner of the main
     menu and both "Enable Global Plugins" and "Enable GameCore Plugins" are checked.

Linux / Steam Deck / Proton:
  1. Subscribe to Civ6 Optimization Max on Steam Workshop.
  2. In Steam -> Properties -> Launch Options for Civilization VI, set:
       WINEDLLOVERRIDES="winmm=n,b" %command%
     (Recommended on modern kernels:
       PROTON_USE_NTSYNC=1 WINEDLLOVERRIDES="winmm=n,b" %command%)
  3. Launch Civ 6, enable "Civ6 Optimization Max" in Additional Content -> Mods,
     and start or load any Gathering Storm game once.
     The bundled thin shell automatically installs the split-proxy loader
     (winmm.dll + Civ6DllLoader.runtime.dll) into Base/Binaries/Win64Steam/.
  4. Quit and relaunch Civilization VI once. Verify the gear icon appears in the
     top-right of the main menu with Global & GameCore plugins enabled.

Configuration
-------------
Click the "Optimization Menu" button in the top-right of the Civilization VI
main menu (next to the gear icon) to toggle individual modules, tune buffers/
affinity/compression, or apply presets. After clicking "Save Settings", restart
Civilization VI completely for changes to take effect.

You can also edit the INI directly:
  Binaries/Win64/Plugins/Civ6PerfLinux.ini

Uninstall
---------
1. In the Civilization VI main menu, click the gear icon (top-right) ->
   "Uninstall Loader" -> click again to confirm.
   This automatically removes both winmm.dll and Civ6DllLoader.runtime.dll
   from Base/Binaries/Win64Steam/ (deleted immediately on Linux/Proton, or
   retired to *_Old.dll on Windows) along with symbol caches.
2. Disable or unsubscribe from Civ6 Optimization Max (and any other mods
   using Civ6DllLoader), then restart the game.
3. (Linux/Proton optional) Remove WINEDLLOVERRIDES="winmm=n,b" %command% from
   Steam Launch Options (leaving it is also safe because n,b falls back to
   Wine's builtin winmm once winmm.dll is removed).
   Manual fallback: delete Base/Binaries/Win64Steam/winmm.dll and
   Base/Binaries/Win64Steam/Civ6DllLoader.runtime.dll directly.

Credits
-------
- Civ6DllLoader (https://github.com/sociometry/Civ6DllLoader) by sociometry
- civ6-performance (https://github.com/bingyang1132/civ6-performance) by bingyang1132 (MIT)
  SQL/Lua optimizations and foundational native code/targets adapted for SyncFix,
  SaveList, ModQuery, PlotScan, GreatWorks, and BuildingYields.

Source & Issue Tracker
----------------------
https://github.com/amas127/civ6-optimization-max
