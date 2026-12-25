#!/usr/bin/env python3
"""Assemble and verify Steam Workshop & GitHub Release artifacts for Civ6 Optimization Max."""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

MOD_GUID = "f4b8c3e2-9a5d-4e71-b824-6d1c3e9a5b70"
MOD_DIR_NAME = "Civ6OptimizationMax"
DEFAULT_WORKSHOP_ID = "3862755754"


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_rev(repo_dir: pathlib.Path) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "--short=12", "HEAD"],
        capture_output=True,
        text=True,
    )
    return res.stdout.strip() if res.returncode == 0 else "unknown"


def parse_loader_version(loader_dir: pathlib.Path) -> tuple[int, int, int]:
    hdr = (loader_dir / "common" / "LoaderVersion.h").read_text(encoding="utf-8")
    maj = int(re.search(r"#define\s+CIV6_DLL_LOADER_VERSION_MAJOR\s+(\d+)", hdr).group(1))
    min_ = int(re.search(r"#define\s+CIV6_DLL_LOADER_VERSION_MINOR\s+(\d+)", hdr).group(1))
    pat = int(re.search(r"#define\s+CIV6_DLL_LOADER_VERSION_PATCH\s+(\d+)", hdr).group(1))
    return (maj, min_, pat)


def read_rcdata105_version(dll_path: pathlib.Path) -> tuple[int, int, int] | None:
    data = dll_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off:pe_off + 4] != b"PE\0\0":
        return None
    num_sec = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_sz = struct.unpack_from("<H", data, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_sz
    rsrc_sec = None
    for i in range(num_sec):
        off = sec_off + i * 40
        if data[off:off + 8].rstrip(b"\0") == b".rsrc":
            _, rva, raw_sz, raw_off = struct.unpack_from("<IIII", data, off + 8)
            rsrc_sec = (rva, raw_off, raw_sz)
            break
    if not rsrc_sec:
        return None
    rsrc_rva, rsrc_raw, rsrc_sz = rsrc_sec
    rsrc = data[rsrc_raw:rsrc_raw + rsrc_sz]

    def find_entry(dir_off: int, target_id: int) -> tuple[bool, int] | None:
        if dir_off + 16 > len(rsrc):
            return None
        n_named, n_id = struct.unpack_from("<HH", rsrc, dir_off + 12)
        base = dir_off + 16 + n_named * 8
        for i in range(n_id):
            e_off = base + i * 8
            if e_off + 8 > len(rsrc):
                break
            eid, val = struct.unpack_from("<II", rsrc, e_off)
            if eid == target_id:
                return (bool(val & 0x80000000), val & 0x7FFFFFFF)
        return None

    rc_dir = find_entry(0, 10)
    if not rc_dir or not rc_dir[0]:
        return None
    id_dir = find_entry(rc_dir[1], 105)
    if not id_dir or not id_dir[0]:
        return None
    lang_off = id_dir[1]
    if lang_off + 24 > len(rsrc):
        return None
    n_named, n_id = struct.unpack_from("<HH", rsrc, lang_off + 12)
    if n_named + n_id == 0:
        return None
    _, data_entry_off = struct.unpack_from("<II", rsrc, lang_off + 16)
    if data_entry_off & 0x80000000:
        return None
    data_rva, data_sz = struct.unpack_from("<II", rsrc, data_entry_off)
    if data_sz != 12:
        return None
    payload_off = data_rva - rsrc_rva
    if payload_off < 0 or payload_off + 12 > len(rsrc):
        return None
    magic, fmt, major, minor, patch = struct.unpack_from("<IHHHH", rsrc, payload_off)
    if magic != 0x54523643 or fmt != 1:
        return None
    return (major, minor, patch)


def render_template(src: pathlib.Path, dst: pathlib.Path, subs: dict[str, str]) -> None:
    text = src.read_text(encoding="utf-8")
    for k, v in subs.items():
        text = text.replace(f"@{k}@", v)
    leftover = re.findall(r"@[A-Z0-9_]+@", text)
    if leftover:
        raise RuntimeError(f"Unreplaced placeholders in {src}: {leftover}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8", newline="\n")


def make_release_ini(src_ini: pathlib.Path, dst_ini: pathlib.Path, keep_profiler: bool) -> None:
    lines = src_ini.read_text(encoding="utf-8").splitlines()
    if keep_profiler:
        dst_ini.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return

    out: list[str] = []
    in_profiler = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_profiler = (stripped.lower() == "[profiler]")
            out.append(line)
            continue
        if in_profiler:
            if stripped.startswith("; Lightweight GameCore_XP2 hotspot profiler"):
                out.append("; Lightweight GameCore_XP2 hotspot profiler (release default: Enable=0 for zero overhead).")
                continue
            if re.match(r"^Enable\s*=", stripped):
                out.append("Enable=0")
                continue
            if re.match(r"^LogEveryTurn\s*=", stripped):
                out.append("LogEveryTurn=0")
                continue
        out.append(line)
    dst_ini.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


def write_zip_from_dir(src_dir: pathlib.Path, zip_path: pathlib.Path, root_prefix: str = "") -> int:
    files = sorted(p for p in src_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in files:
            rel = f.relative_to(src_dir).as_posix()
            arc = f"{root_prefix}/{rel}" if root_prefix else rel
            zf.write(f, arc)
    return len(files)


def main() -> int:
    ap = argparse.ArgumentParser(description="Package Civ6 Optimization Max for Steam Workshop & Releases")
    ap.add_argument("--root", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1])
    ap.add_argument("--build-loader", type=pathlib.Path, default=None)
    ap.add_argument("--build-patch", type=pathlib.Path, default=None)
    ap.add_argument("--dist", type=pathlib.Path, default=None)
    ap.add_argument("--version", type=str, default=None)
    ap.add_argument(
        "--workshop-id",
        type=str,
        default=DEFAULT_WORKSHOP_ID,
        help=f"Published Steam Workshop item ID (default: {DEFAULT_WORKSHOP_ID}; 0 for first upload)",
    )
    ap.add_argument("--keep-profiler", action="store_true", help="Do not force [Profiler] Enable=0 in release INI")
    args = ap.parse_args()

    root = args.root.resolve()
    loader_src = root / "Civ6DllLoader"
    patch_src = root / "civ6-perf-linux-patch"
    build_loader = (args.build_loader or (root / "build" / "Civ6DllLoader")).resolve()
    build_patch = (args.build_patch or (root / "build" / "civ6-perf-linux-patch")).resolve()
    dist = (args.dist or (root / "dist")).resolve()

    mod_version = (args.version or (root / "VERSION").read_text(encoding="utf-8").strip())
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", mod_version)
    if not m:
        raise ValueError(f"VERSION must be MAJOR.MINOR.PATCH, got: {mod_version!r}")
    mod_ver_int = str(int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3)))

    loader_ver_tuple = parse_loader_version(loader_src)
    loader_ver = f"{loader_ver_tuple[0]}.{loader_ver_tuple[1]}.{loader_ver_tuple[2]}"

    # Verify required built binaries exist
    bin_shell = build_loader / "GameCore_XP2_Shell_FinalRelease.dll"
    bin_proxy = build_loader / "winmm.dll"
    bin_runtime = build_loader / "Civ6DllLoader.runtime.dll"
    bin_global = build_patch / "Civ6PerfLinux_Global.dll"
    bin_gamecore = build_patch / "Civ6PerfLinux_GameCore.dll"
    for p in (bin_shell, bin_proxy, bin_runtime, bin_global, bin_gamecore):
        if not p.is_file():
            raise FileNotFoundError(f"Required built binary missing: {p}")

    # Verify RCDATA 105 consistency and thin proxy size before packaging
    proxy_rc = read_rcdata105_version(bin_proxy)
    runtime_rc = read_rcdata105_version(bin_runtime)
    if proxy_rc != loader_ver_tuple or runtime_rc != loader_ver_tuple:
        raise RuntimeError(
            f"RCDATA 105 mismatch: header={loader_ver_tuple}, proxy={proxy_rc}, runtime={runtime_rc}"
        )
    if bin_proxy.stat().st_size >= 100_000:
        raise RuntimeError(f"Expected thin winmm.dll proxy (<100 KB), got {bin_proxy.stat().st_size} bytes")

    # Assemble dist/Civ6OptimizationMax/
    mod_dir = dist / MOD_DIR_NAME
    if mod_dir.exists():
        shutil.rmtree(mod_dir)
    for sub in (
        "Binaries/Win64/Plugins/Global",
        "Binaries/Win64/Plugins/GameCore",
        "Data",
        "SQL",
        "UI/FrontEnd",
    ):
        (mod_dir / sub).mkdir(parents=True, exist_ok=True)

    # 1. Bundled split-proxy Civ6DllLoader
    dst_shell = mod_dir / "Binaries/Win64/GameCore_XP2_Shell_FinalRelease.dll"
    dst_proxy = mod_dir / "Binaries/Win64/Civ6DllLoader.proxy.dll"
    dst_runtime = mod_dir / "Binaries/Win64/Civ6DllLoader.runtime.dll"
    shutil.copy2(bin_shell, dst_shell)
    shutil.copy2(bin_proxy, dst_proxy)
    shutil.copy2(bin_runtime, dst_runtime)

    # 2. Native plugin hosts + release INI
    shutil.copy2(bin_global, mod_dir / "Binaries/Win64/Plugins/Global/Civ6PerfLinux_Global.dll")
    shutil.copy2(bin_gamecore, mod_dir / "Binaries/Win64/Plugins/GameCore/Civ6PerfLinux_GameCore.dll")
    make_release_ini(
        patch_src / "assets/Civ6PerfLinux.ini",
        mod_dir / "Binaries/Win64/Plugins/Civ6PerfLinux.ini",
        keep_profiler=args.keep_profiler,
    )

    # 3. Optional SQL/Lua layer + FrontEnd Optimization Config UI from civ6-perf-linux-patch
    lua_sql = patch_src / "assets/lua_sql"
    shutil.copy2(lua_sql / "SQL/AutoCivPerf_CreateIndexes.sql", mod_dir / "SQL/AutoCivPerf_CreateIndexes.sql")
    shutil.copy2(lua_sql / "SQL/AutoCivPerf_DropIndexes.sql", mod_dir / "SQL/AutoCivPerf_DropIndexes.sql")
    shutil.copy2(lua_sql / "UI/FrontEnd/LoadSaveMenu_Shared.lua", mod_dir / "UI/FrontEnd/LoadSaveMenu_Shared.lua")
    shutil.copy2(lua_sql / "Civ6Performance_LuaFix.lua", mod_dir / "Civ6Performance_LuaFix.lua")

    config_ui_dir = patch_src / "assets/ui/FrontEnd"
    shutil.copy2(
        config_ui_dir / "FrontEndUI_Civ6PerfConfig.xml",
        mod_dir / "UI/FrontEnd/FrontEndUI_Civ6PerfConfig.xml",
    )
    shutil.copy2(
        config_ui_dir / "FrontEndUI_Civ6PerfConfig.lua",
        mod_dir / "UI/FrontEnd/FrontEndUI_Civ6PerfConfig.lua",
    )
    # Validate XML well-formedness of the FrontEnd Config UI
    ET.parse(mod_dir / "UI/FrontEnd/FrontEndUI_Civ6PerfConfig.xml")

    # 4. Mod manifests, Config.sql, marker, docs, license, third-party notice
    preview_file = ""
    for cand in (root / "workshop/preview.jpg", root / "workshop/preview.png"):
        if cand.is_file():
            sz = cand.stat().st_size
            if sz >= 1_000_000:
                raise RuntimeError(f"Steam Workshop preview image must be < 1 MB: {cand} ({sz:,} bytes)")
            preview_file = str(cand.resolve())
            break

    subs = {
        "MOD_GUID": MOD_GUID,
        "MOD_VERSION": mod_version,
        "MOD_VERSION_INT": mod_ver_int,
        "LOADER_VERSION": loader_ver,
        "LOADER_COMMIT": git_rev(loader_src),
        "PATCH_COMMIT": git_rev(patch_src),
        "SHA256_SHELL": sha256_file(dst_shell),
        "SHA256_PROXY": sha256_file(dst_proxy),
        "SHA256_RUNTIME": sha256_file(dst_runtime),
        "WORKSHOP_ID": args.workshop_id,
        "CONTENT_FOLDER": str(mod_dir),
        "PREVIEW_FILE": preview_file,
    }
    render_template(root / "mod/Civ6OptimizationMax.modinfo.in", mod_dir / "Civ6OptimizationMax.modinfo", subs)
    render_template(
        root / "mod/Data/Civ6OptimizationMax_Config.sql.in",
        mod_dir / "Data/Civ6OptimizationMax_Config.sql",
        subs,
    )
    shutil.copy2(root / "mod/Data/Civ6OptimizationMax_InGame.txt", mod_dir / "Data/Civ6OptimizationMax_InGame.txt")
    shutil.copy2(root / "LICENSE", mod_dir / "LICENSE.txt")
    shutil.copy2(root / "mod/README_WORKSHOP.txt", mod_dir / "README.txt")
    render_template(
        root / "mod/THIRD_PARTY_Civ6DllLoader.txt.in",
        mod_dir / "THIRD_PARTY_Civ6DllLoader.txt",
        subs,
    )

    # 5. Validate .modinfo <Files> and Config.sql PackageId consistency
    modinfo_path = mod_dir / "Civ6OptimizationMax.modinfo"
    tree = ET.parse(modinfo_path)
    root_el = tree.getroot()
    if root_el.attrib.get("id") != MOD_GUID:
        raise RuntimeError(f"modinfo id mismatch: {root_el.attrib.get('id')} != {MOD_GUID}")
    config_sql = (mod_dir / "Data/Civ6OptimizationMax_Config.sql").read_text(encoding="utf-8")
    if f"PackageId = '{MOD_GUID}'" not in config_sql:
        raise RuntimeError("Config.sql PackageId does not match modinfo Mod id")

    declared_files = [el.text.strip() for el in tree.findall(".//Files/File") if el.text]
    missing = [rel for rel in declared_files if not (mod_dir / rel).is_file()]
    if missing:
        raise RuntimeError(f"Missing files referenced by Civ6OptimizationMax.modinfo: {missing}")

    if not args.keep_profiler:
        ini_txt = (mod_dir / "Binaries/Win64/Plugins/Civ6PerfLinux.ini").read_text(encoding="utf-8")
        prof_section = ini_txt.split("[Profiler]", 1)[1]
        if "\nEnable=0\n" not in prof_section:
            raise RuntimeError("Release Civ6PerfLinux.ini failed check: [Profiler] Enable=0 not set")

    # 6. Write SHA256SUMS.txt covering every packaged file
    checksum_lines = []
    for p in sorted(f for f in mod_dir.rglob("*") if f.is_file() and f.name != "SHA256SUMS.txt"):
        rel = p.relative_to(mod_dir).as_posix()
        checksum_lines.append(f"{sha256_file(p)}  {rel}")
    (mod_dir / "SHA256SUMS.txt").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8", newline="\n")

    # 7. Package distributable ZIP archives
    mod_zip = dist / f"Civ6OptimizationMax-v{mod_version}.zip"
    n_mod = write_zip_from_dir(mod_dir, mod_zip, root_prefix=MOD_DIR_NAME)

    loader_stage = dist / "_loader_stage"
    if loader_stage.exists():
        shutil.rmtree(loader_stage)
    loader_stage.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bin_proxy, loader_stage / "winmm.dll")
    shutil.copy2(bin_runtime, loader_stage / "Civ6DllLoader.runtime.dll")
    shutil.copy2(mod_dir / "THIRD_PARTY_Civ6DllLoader.txt", loader_stage / "THIRD_PARTY_Civ6DllLoader.txt")
    (loader_stage / "SHA256SUMS.txt").write_text(
        f"{sha256_file(bin_proxy)}  winmm.dll\n"
        f"{sha256_file(bin_runtime)}  Civ6DllLoader.runtime.dll\n",
        encoding="utf-8",
        newline="\n",
    )
    loader_zip = dist / f"Civ6DllLoader-split-proxy-v{loader_ver}.zip"
    n_loader = write_zip_from_dir(loader_stage, loader_zip)
    shutil.rmtree(loader_stage)

    # 8. Render SteamCMD VDF manifest in dist/
    render_template(root / "workshop/workshop_upload.vdf.in", dist / "workshop_upload.vdf", subs)

    print(f"Verified all {len(declared_files)} <File> entries in Civ6OptimizationMax.modinfo")
    print(f"Packaged Workshop folder : {mod_dir} ({len(checksum_lines)} files + SHA256SUMS.txt)")
    print(f"Packaged Workshop ZIP    : {mod_zip} ({n_mod} files, {mod_zip.stat().st_size:,} bytes)")
    print(f"Packaged Loader ZIP      : {loader_zip} ({n_loader} files, {loader_zip.stat().st_size:,} bytes)")
    print(f"Rendered SteamCMD VDF    : {dist / 'workshop_upload.vdf'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
