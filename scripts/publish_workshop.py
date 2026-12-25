#!/usr/bin/env python3
"""Create or update the Civ 6 Steam Workshop item via the running Steam desktop client.

Civilization VI (Consumer AppID 289070) has 0 bytes of Steam Cloud quota, so SteamCMD
cannot upload Workshop preview images onto it. Normal Civ 6 Workshop mods are created
and updated by Creator AppID 404350 (Sid Meier's Civilization VI Development Tools,
1 GB Cloud quota) targeting Consumer AppID 289070.

This script drives libsteam_api.so's Flat C API directly through the locally running,
logged-in Steam desktop client (no SteamCMD login kick, full preview/tag/localization
support).
"""

from __future__ import annotations

import argparse
import ctypes
import os
import pathlib
import re
import struct
import sys
import tempfile
import time

DEFAULT_CREATOR_APPID = 404350
DEFAULT_CONSUMER_APPID = 289070
DEFAULT_PUBLISHED_FILE_ID = 3862755754

ERESULT_NAMES = {
    1: "OK",
    2: "Fail",
    3: "NoConnection",
    8: "InvalidParam",
    9: "FileNotFound",
    15: "AccessDenied",
    16: "Timeout",
    20: "ServiceUnavailable",
    21: "NotLoggedOn",
    24: "InsufficientPrivilege",
    25: "LimitExceeded",
    29: "DuplicateRequest",
    42: "NoMatch",
    63: "ServiceReadOnly",
    84: "RateLimitExceeded",
}

UPDATE_STATUS_NAMES = {
    0: "Invalid",
    1: "PreparingConfig",
    2: "PreparingContent",
    3: "UploadingContent",
    4: "UploadingPreviewFile",
    5: "CommittingChanges",
}

VISIBILITY_NAMES = {
    0: "Public",
    1: "FriendsOnly",
    2: "Private",
    3: "Unlisted",
}


class SubmitItemUpdateResult_t(ctypes.Structure):
    _fields_ = [
        ("m_eResult", ctypes.c_int32),
        ("m_bUserNeedsToAcceptWorkshopLegalAgreement", ctypes.c_bool),
        ("_pad", ctypes.c_uint8 * 3),
        ("m_nPublishedFileId", ctypes.c_uint64),
    ]


class SubmitItemUpdateResultLegacy_t(ctypes.Structure):
    _fields_ = [
        ("m_eResult", ctypes.c_int32),
        ("m_bUserNeedsToAcceptWorkshopLegalAgreement", ctypes.c_bool),
        ("_pad", ctypes.c_uint8 * 3),
    ]


class SteamParamStringArray_t(ctypes.Structure):
    _fields_ = [
        ("m_ppStrings", ctypes.POINTER(ctypes.c_char_p)),
        ("m_nNumStrings", ctypes.c_int32),
    ]


def is_x86_64_elf(path: pathlib.Path) -> bool:
    try:
        with path.open("rb") as f:
            hdr = f.read(20)
        return len(hdr) == 20 and hdr[:5] == b"\x7fELF\x02" and struct.unpack_from("<H", hdr, 18)[0] == 62
    except OSError:
        return False


def steam_library_roots() -> list[pathlib.Path]:
    home = pathlib.Path.home()
    roots: list[pathlib.Path] = []
    candidates = [
        home / ".local/share/Steam",
        home / ".steam/steam",
        home / ".steam/root",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]
    seen: set[pathlib.Path] = set()
    for base in candidates:
        if not base.is_dir():
            continue
        r = base.resolve()
        if r not in seen:
            seen.add(r)
            roots.append(r)
        vdf = r / "steamapps/libraryfolders.vdf"
        if vdf.is_file():
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
                    p = pathlib.Path(m.group(1)).resolve()
                    if p.is_dir() and p not in seen:
                        seen.add(p)
                        roots.append(p)
            except OSError:
                pass
    return roots


def find_libsteam_api() -> tuple[pathlib.Path, str, str, str, str] | None:
    """Find the newest 64-bit libsteam_api.so with Flat C UGC & Utils symbols."""
    best: tuple[int, pathlib.Path, str, str, str, str] | None = None
    search_dirs: list[pathlib.Path] = []
    for root in steam_library_roots():
        common = root / "steamapps/common"
        if common.is_dir():
            search_dirs.append(common)

    skip_dirs = {
        "assets",
        "textures",
        "models",
        "maps",
        "audio",
        "sounds",
        "movies",
        "videos",
        "screenshots",
        "logs",
    }
    for sdir in search_dirs:
        for dirpath, dirnames, filenames in os.walk(sdir):
            rel_depth = len(pathlib.Path(dirpath).relative_to(sdir).parts)
            if rel_depth >= 6:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in dirnames if d.lower() not in skip_dirs]
            if "libsteam_api.so" not in filenames:
                continue
            cand = pathlib.Path(dirpath) / "libsteam_api.so"
            if not is_x86_64_elf(cand):
                continue
            try:
                blob = cand.read_bytes()
            except OSError:
                continue
            if b"SteamAPI_ISteamUGC_StartItemUpdate" not in blob:
                continue
            ugc_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUGC_v0\d\d", blob)}, reverse=True)
            utils_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUtils_v0\d\d", blob)}, reverse=True)
            rs_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamRemoteStorage_v0\d\d", blob)}, reverse=True)
            user_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUser_v0\d\d", blob)}, reverse=True)
            if not ugc_vers or not utils_vers:
                continue
            ver_num = int(ugc_vers[0][-3:])
            if best is None or ver_num > best[0]:
                best = (
                    ver_num,
                    cand,
                    ugc_vers[0],
                    utils_vers[0],
                    rs_vers[0] if rs_vers else "",
                    user_vers[0] if user_vers else "",
                )

    if best is None:
        return None
    return (best[1], best[2], best[3], best[4], best[5])


def detect_symbols(lib_path: pathlib.Path) -> tuple[str, str, str, str]:
    blob = lib_path.read_bytes()
    ugc_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUGC_v0\d\d", blob)}, reverse=True)
    utils_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUtils_v0\d\d", blob)}, reverse=True)
    rs_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamRemoteStorage_v0\d\d", blob)}, reverse=True)
    user_vers = sorted({m.decode() for m in re.findall(rb"SteamAPI_SteamUser_v0\d\d", blob)}, reverse=True)
    if not ugc_vers or not utils_vers or b"SteamAPI_ISteamUGC_StartItemUpdate" not in blob:
        raise RuntimeError(f"{lib_path} does not export Flat C SteamUGC/SteamUtils symbols")
    return ugc_vers[0], utils_vers[0], (rs_vers[0] if rs_vers else ""), (user_vers[0] if user_vers else "")


def wait_api_call(
    run_callbacks,
    is_completed,
    utils,
    api_call: int,
    timeout: float,
    progress_fn=None,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run_callbacks()
        if progress_fn is not None:
            progress_fn()
        failed = ctypes.c_bool(False)
        if is_completed(utils, api_call, ctypes.byref(failed)):
            if failed.value:
                raise RuntimeError("Steam IPC call failed (pbFailed=True)")
            return True
        time.sleep(0.2)
    return False


def parse_tags(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    tags = [t.strip() for t in raw.split(",") if t.strip()]
    if not tags:
        raise ValueError("--tags must contain at least one non-empty tag")
    return tags


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Create or update a Civ 6 Steam Workshop item via the running Steam desktop client."
    )
    ap.add_argument(
        "--creator-appid",
        type=int,
        default=DEFAULT_CREATOR_APPID,
        help=f"Creator AppID with Steam Cloud quota (default: {DEFAULT_CREATOR_APPID}, Civ 6 Dev Tools)",
    )
    ap.add_argument(
        "--consumer-appid",
        type=int,
        default=DEFAULT_CONSUMER_APPID,
        help=f"Consumer AppID (default: {DEFAULT_CONSUMER_APPID}, Civ 6)",
    )
    ap.add_argument(
        "--published-file-id",
        type=int,
        default=DEFAULT_PUBLISHED_FILE_ID,
        help=f"Workshop PublishedFileId to update (default: {DEFAULT_PUBLISHED_FILE_ID}; use --create or 0 for a new item)",
    )
    ap.add_argument(
        "--create",
        action="store_true",
        help="Create a brand-new Workshop item (equivalent to --published-file-id 0)",
    )
    ap.add_argument("--content-folder", type=pathlib.Path, default=None, help="Path to staged mod content directory")
    ap.add_argument("--preview", type=pathlib.Path, default=None, help="Path to preview image (.jpg/.png < 1 MB)")
    ap.add_argument("--title", type=str, default=None, help="Workshop item title")
    ap.add_argument("--description-file", type=pathlib.Path, default=None, help="Path to BBCode description file")
    ap.add_argument(
        "--language",
        type=str,
        default=None,
        help="Steam API language code for --title/--description-file (e.g. english, schinese, tchinese)",
    )
    ap.add_argument(
        "--tags",
        type=str,
        default=None,
        help='Comma-separated Workshop tags (e.g. "Utility,UI,Expansion: Gathering Storm")',
    )
    ap.add_argument(
        "--visibility",
        type=int,
        default=None,
        choices=[0, 1, 2, 3],
        help="0=Public, 1=FriendsOnly, 2=Private, 3=Unlisted",
    )
    ap.add_argument("--changenote", type=str, default="Update", help="Workshop update change note")
    ap.add_argument("--steam-api", type=pathlib.Path, default=None, help="Explicit path to 64-bit libsteam_api.so")
    ap.add_argument("--warmup", type=float, default=2.0, help="Seconds to pump callbacks after init (default: 2.0)")
    ap.add_argument("--timeout", type=int, default=180, help="Timeout in seconds (default: 180)")
    ap.add_argument("--dry-run", action="store_true", help="Validate inputs and print planned update without calling Steam")
    args = ap.parse_args()

    pub_id = 0 if args.create else args.published_file_id

    try:
        tags = parse_tags(args.tags)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    preview_path = None
    if args.preview is not None:
        preview_path = args.preview.resolve()
        if not preview_path.is_file():
            print(f"ERROR: preview file not found: {preview_path}", file=sys.stderr)
            return 1
        if preview_path.stat().st_size >= 1_000_000:
            print(f"ERROR: preview file must be < 1 MB ({preview_path.stat().st_size:,} bytes)", file=sys.stderr)
            return 1

    content_path = None
    if args.content_folder is not None:
        content_path = args.content_folder.resolve()
        if not content_path.is_dir():
            print(f"ERROR: content folder not found: {content_path}", file=sys.stderr)
            return 1
        if not list(content_path.glob("*.modinfo")):
            print(f"WARNING: no .modinfo file found at top level of {content_path}", file=sys.stderr)

    desc_text = None
    if args.description_file is not None:
        desc_path = args.description_file.resolve()
        if not desc_path.is_file():
            print(f"ERROR: description file not found: {desc_path}", file=sys.stderr)
            return 1
        desc_text = desc_path.read_text(encoding="utf-8")

    if args.language is not None and args.title is None and desc_text is None:
        print("ERROR: --language only applies when --title or --description-file is also provided.", file=sys.stderr)
        return 1

    has_changes = any(
        x is not None for x in (content_path, preview_path, args.title, desc_text, tags, args.visibility)
    )
    if pub_id != 0 and not has_changes:
        print(
            "ERROR: nothing to update. Pass at least one of --content-folder, --preview, "
            "--title, --description-file, --tags, or --visibility.",
            file=sys.stderr,
        )
        return 1

    print(f"Creator AppID         : {args.creator_appid}")
    print(f"Consumer AppID        : {args.consumer_appid}")
    print(f"PublishedFileId       : {pub_id} ({'NEW' if pub_id == 0 else 'UPDATE'})")
    if content_path:
        print(f"Content folder        : {content_path}")
    if preview_path:
        print(f"Preview image         : {preview_path} ({preview_path.stat().st_size:,} bytes)")
    if args.language:
        print(f"Update language       : {args.language}")
    if args.title is not None:
        print(f"Title                 : {args.title}")
    if desc_text is not None:
        print(f"Description           : {args.description_file.resolve()} ({len(desc_text):,} chars)")
    if tags is not None:
        print(f"Tags                  : {', '.join(tags)}")
    if args.visibility is not None:
        print(f"Visibility            : {args.visibility} ({VISIBILITY_NAMES[args.visibility]})")
    print(f"Changenote            : {args.changenote}")

    if args.dry_run:
        print("Dry run complete — no Steam API calls were made.")
        return 0

    if args.steam_api:
        lib_path = args.steam_api.resolve()
        if not is_x86_64_elf(lib_path):
            print(f"ERROR: not a 64-bit x86_64 ELF: {lib_path}", file=sys.stderr)
            return 1
        ugc_sym, utils_sym, rs_sym, user_sym = detect_symbols(lib_path)
    else:
        found = find_libsteam_api()
        if not found:
            print(
                "ERROR: could not find a 64-bit libsteam_api.so with Flat C API in your Steam libraries.\n"
                "Pass --steam-api /path/to/libsteam_api.so explicitly.",
                file=sys.stderr,
            )
            return 1
        lib_path, ugc_sym, utils_sym, rs_sym, user_sym = found

    print(f"Using libsteam_api.so : {lib_path} ({ugc_sym}, {utils_sym})")

    os.environ["SteamAppId"] = str(args.creator_appid)
    os.environ["SteamGameId"] = str(args.creator_appid)

    with tempfile.TemporaryDirectory(prefix="steam_ugc_publish_") as tmpdir:
        (pathlib.Path(tmpdir) / "steam_appid.txt").write_text(f"{args.creator_appid}\n", encoding="utf-8")
        orig_cwd = os.getcwd()
        os.chdir(tmpdir)
        try:
            lib = ctypes.CDLL(str(lib_path))

            if hasattr(lib, "SteamAPI_InitFlat"):
                init_flat = lib.SteamAPI_InitFlat
                init_flat.argtypes = [ctypes.c_char_p]
                init_flat.restype = ctypes.c_int32
                err_buf = ctypes.create_string_buffer(1024)
                rc = init_flat(err_buf)
                if rc != 0:
                    print(
                        f"ERROR: SteamAPI_InitFlat failed ({rc}): {err_buf.value.decode(errors='replace')}",
                        file=sys.stderr,
                    )
                    return 2
            else:
                init_fn = lib.SteamAPI_Init
                init_fn.argtypes = []
                init_fn.restype = ctypes.c_bool
                if not init_fn():
                    print(
                        "ERROR: SteamAPI_Init failed. Make sure the Steam desktop client is running and logged in.",
                        file=sys.stderr,
                    )
                    return 2

            run_callbacks = lib.SteamAPI_RunCallbacks
            run_callbacks.argtypes = []
            run_callbacks.restype = None

            shutdown_fn = lib.SteamAPI_Shutdown
            shutdown_fn.argtypes = []
            shutdown_fn.restype = None

            try:
                get_ugc = getattr(lib, ugc_sym)
                get_ugc.argtypes = []
                get_ugc.restype = ctypes.c_void_p

                get_utils = getattr(lib, utils_sym)
                get_utils.argtypes = []
                get_utils.restype = ctypes.c_void_p

                ugc = get_ugc()
                utils = get_utils()
                if not ugc or not utils:
                    print("ERROR: failed to obtain ISteamUGC or ISteamUtils", file=sys.stderr)
                    return 3

                if user_sym and hasattr(lib, user_sym) and hasattr(lib, "SteamAPI_ISteamUser_BLoggedOn"):
                    get_user = getattr(lib, user_sym)
                    get_user.argtypes = []
                    get_user.restype = ctypes.c_void_p
                    user_ptr = get_user()
                    b_logged_on = lib.SteamAPI_ISteamUser_BLoggedOn
                    b_logged_on.argtypes = [ctypes.c_void_p]
                    b_logged_on.restype = ctypes.c_bool
                    logged_on = b_logged_on(user_ptr) if user_ptr else False
                    print(f"SteamUser BLoggedOn   : {logged_on}")
                    if not logged_on:
                        print("ERROR: Steam desktop client is not logged in (ensure no steamcmd session kicked it).", file=sys.stderr)
                        return 2

                if rs_sym and hasattr(lib, rs_sym):
                    get_rs = getattr(lib, rs_sym)
                    get_rs.argtypes = []
                    get_rs.restype = ctypes.c_void_p
                    rs = get_rs()
                    if rs and hasattr(lib, "SteamAPI_ISteamRemoteStorage_GetQuota"):
                        tot = ctypes.c_uint64(0)
                        avail = ctypes.c_uint64(0)
                        f_q = lib.SteamAPI_ISteamRemoteStorage_GetQuota
                        f_q.argtypes = [
                            ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_uint64),
                            ctypes.POINTER(ctypes.c_uint64),
                        ]
                        f_q.restype = ctypes.c_bool
                        f_q(rs, ctypes.byref(tot), ctypes.byref(avail))
                        print(f"Steam Cloud quota     : {avail.value:,}/{tot.value:,} bytes")

                if args.warmup > 0:
                    end_warm = time.monotonic() + args.warmup
                    while time.monotonic() < end_warm:
                        run_callbacks()
                        time.sleep(0.1)

                is_completed = lib.SteamAPI_ISteamUtils_IsAPICallCompleted
                is_completed.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_bool)]
                is_completed.restype = ctypes.c_bool

                get_result = lib.SteamAPI_ISteamUtils_GetAPICallResult
                get_result.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint64,
                    ctypes.c_void_p,
                    ctypes.c_int32,
                    ctypes.c_int32,
                    ctypes.POINTER(ctypes.c_bool),
                ]
                get_result.restype = ctypes.c_bool

                if pub_id == 0:
                    create_item = lib.SteamAPI_ISteamUGC_CreateItem
                    create_item.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32]
                    create_item.restype = ctypes.c_uint64
                    # 0 = k_EWorkshopFileTypeCommunity
                    c_call = create_item(ugc, args.consumer_appid, 0)
                    if not c_call:
                        print("ERROR: CreateItem returned 0", file=sys.stderr)
                        return 4
                    print("Creating new Workshop item...")
                    if not wait_api_call(run_callbacks, is_completed, utils, c_call, args.timeout):
                        print("ERROR: Timed out waiting for CreateItemResult_t", file=sys.stderr)
                        return 8
                    # CreateItemResult_t (pack=4 on Linux): int32 m_eResult @0, uint64 m_nPublishedFileId @4, bool @12
                    raw = ctypes.create_string_buffer(16)
                    cb_failed = ctypes.c_bool(False)
                    if not get_result(utils, c_call, raw, 16, 3403, ctypes.byref(cb_failed)) or cb_failed.value:
                        print("ERROR: GetAPICallResult(CreateItemResult_t) failed", file=sys.stderr)
                        return 6
                    c_res, pub_id, c_legal = struct.unpack_from("<iQ?", raw.raw, 0)
                    print(
                        f"CreateItem result     : {ERESULT_NAMES.get(c_res, str(c_res))} (code={c_res}), "
                        f"PublishedFileId={pub_id}, needsLegalAgreement={c_legal}"
                    )
                    if c_res != 1 or pub_id == 0:
                        return 7

                start_update = lib.SteamAPI_ISteamUGC_StartItemUpdate
                start_update.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint64]
                start_update.restype = ctypes.c_uint64

                handle = start_update(ugc, args.consumer_appid, pub_id)
                if not handle:
                    print("ERROR: StartItemUpdate returned 0", file=sys.stderr)
                    return 4

                if args.language is not None:
                    f_lang = lib.SteamAPI_ISteamUGC_SetItemUpdateLanguage
                    f_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                    f_lang.restype = ctypes.c_bool
                    if not f_lang(ugc, handle, args.language.encode("utf-8")):
                        print("ERROR: SetItemUpdateLanguage failed", file=sys.stderr)
                        return 4

                if args.title is not None:
                    f_title = lib.SteamAPI_ISteamUGC_SetItemTitle
                    f_title.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                    f_title.restype = ctypes.c_bool
                    if not f_title(ugc, handle, args.title.encode("utf-8")):
                        print("ERROR: SetItemTitle failed", file=sys.stderr)
                        return 4

                if desc_text is not None:
                    f_desc = lib.SteamAPI_ISteamUGC_SetItemDescription
                    f_desc.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                    f_desc.restype = ctypes.c_bool
                    if not f_desc(ugc, handle, desc_text.encode("utf-8")):
                        print("ERROR: SetItemDescription failed", file=sys.stderr)
                        return 4

                if tags is not None:
                    f_tags = lib.SteamAPI_ISteamUGC_SetItemTags
                    # Pass 4th arg bAllowAdminTags=False for ISteamUGC_v020+ (ignored safely by older 3-arg versions on x86_64 SysV ABI).
                    f_tags.argtypes = [
                        ctypes.c_void_p,
                        ctypes.c_uint64,
                        ctypes.POINTER(SteamParamStringArray_t),
                        ctypes.c_bool,
                    ]
                    f_tags.restype = ctypes.c_bool
                    encoded_tags = [t.encode("utf-8") for t in tags]
                    arr = (ctypes.c_char_p * len(encoded_tags))(*encoded_tags)
                    param = SteamParamStringArray_t(
                        m_ppStrings=ctypes.cast(arr, ctypes.POINTER(ctypes.c_char_p)),
                        m_nNumStrings=len(encoded_tags),
                    )
                    if not f_tags(ugc, handle, ctypes.byref(param), False):
                        print("ERROR: SetItemTags failed", file=sys.stderr)
                        return 4

                if args.visibility is not None:
                    f_vis = lib.SteamAPI_ISteamUGC_SetItemVisibility
                    f_vis.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_int32]
                    f_vis.restype = ctypes.c_bool
                    if not f_vis(ugc, handle, args.visibility):
                        print("ERROR: SetItemVisibility failed", file=sys.stderr)
                        return 4

                if content_path is not None:
                    f_content = lib.SteamAPI_ISteamUGC_SetItemContent
                    f_content.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                    f_content.restype = ctypes.c_bool
                    if not f_content(ugc, handle, str(content_path).encode("utf-8")):
                        print("ERROR: SetItemContent failed", file=sys.stderr)
                        return 4

                if preview_path is not None:
                    f_prev = lib.SteamAPI_ISteamUGC_SetItemPreview
                    f_prev.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                    f_prev.restype = ctypes.c_bool
                    if not f_prev(ugc, handle, str(preview_path).encode("utf-8")):
                        print("ERROR: SetItemPreview failed", file=sys.stderr)
                        return 4

                submit_update = lib.SteamAPI_ISteamUGC_SubmitItemUpdate
                submit_update.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_char_p]
                submit_update.restype = ctypes.c_uint64

                get_progress = lib.SteamAPI_ISteamUGC_GetItemUpdateProgress
                get_progress.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint64,
                    ctypes.POINTER(ctypes.c_uint64),
                    ctypes.POINTER(ctypes.c_uint64),
                ]
                get_progress.restype = ctypes.c_int32

                api_call = submit_update(ugc, handle, args.changenote.encode("utf-8"))
                if not api_call:
                    print("ERROR: SubmitItemUpdate returned 0", file=sys.stderr)
                    return 5

                print(f"Submitted update for PublishedFileId {pub_id}. Waiting for Steam...")
                last_state = None

                def poll_progress() -> None:
                    nonlocal last_state
                    b_proc = ctypes.c_uint64(0)
                    b_tot = ctypes.c_uint64(0)
                    st = get_progress(ugc, handle, ctypes.byref(b_proc), ctypes.byref(b_tot))
                    cur = (st, b_proc.value, b_tot.value)
                    if st != (last_state[0] if last_state else None) or (b_tot.value > 0 and cur != last_state):
                        print(f"  Status: {UPDATE_STATUS_NAMES.get(st, str(st))} ({b_proc.value:,}/{b_tot.value:,} bytes)")
                        last_state = cur

                if not wait_api_call(run_callbacks, is_completed, utils, api_call, args.timeout, poll_progress):
                    print("ERROR: Timed out waiting for SubmitItemUpdateResult_t", file=sys.stderr)
                    return 8

                res = SubmitItemUpdateResult_t()
                cb_failed = ctypes.c_bool(False)
                ok = get_result(utils, api_call, ctypes.byref(res), ctypes.sizeof(res), 3404, ctypes.byref(cb_failed))
                if not ok:
                    res_old = SubmitItemUpdateResultLegacy_t()
                    ok = get_result(
                        utils, api_call, ctypes.byref(res_old), ctypes.sizeof(res_old), 3404, ctypes.byref(cb_failed)
                    )
                    if ok:
                        res.m_eResult = res_old.m_eResult
                        res.m_bUserNeedsToAcceptWorkshopLegalAgreement = (
                            res_old.m_bUserNeedsToAcceptWorkshopLegalAgreement
                        )
                if not ok or cb_failed.value:
                    print("ERROR: GetAPICallResult(SubmitItemUpdateResult_t) failed", file=sys.stderr)
                    return 6

                rname = ERESULT_NAMES.get(res.m_eResult, f"EResult({res.m_eResult})")
                print(
                    f"Result: {rname} (code={res.m_eResult}), "
                    f"PublishedFileId={pub_id}, "
                    f"needsLegalAgreement={res.m_bUserNeedsToAcceptWorkshopLegalAgreement}"
                )
                if res.m_eResult == 1:
                    print(f"SUCCESS! https://steamcommunity.com/sharedfiles/filedetails/?id={pub_id}")
                    return 0
                return 7
            finally:
                shutdown_fn()
        finally:
            os.chdir(orig_cwd)


if __name__ == "__main__":
    raise SystemExit(main())
