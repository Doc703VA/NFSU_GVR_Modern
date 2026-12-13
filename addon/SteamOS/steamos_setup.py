#!/usr/bin/env python3
"""
One-run SteamOS installer for NFS Underground GlobalVR (ROG Ally X / Steam Deck / any SteamOS).

  1. finds the two disc images (next to Install-SteamOS.sh or in Downloads, by volume label; if
     missing it opens the archive.org page and waits for the user's downloads)
     and downloads iGThomas's NFSU_GVR_Portable v2.2 from GitHub (checksum-verified): it carries
     the old runtimes; finds Steam, a Proton build and the Steam Linux Runtime on the device
  2. installs the game + ALL runtimes (.NET 1.1 SP1, Visual C++ 7.x, SQLite, DXVK 60fps cap)
     into the Proton prefix Steam itself will use for the shortcut
  3. applies the Hor+ widescreen patch at the screen's resolution
  4. adds "NFS Underground GVR" to Steam; the shortcut starts a launcher script that runs Proton
     the same way the installer does (Steam is restarted)

Run it from Desktop Mode (Install-SteamOS.sh does that for you).
Options:  --width/--height (default 1920x1080, the Ally X panel)   --no-shortcut   --proton NAME
"""
import argparse, glob, hashlib, os, re, shutil, struct, subprocess, sys, time, types, zipfile, zlib

HERE  = os.path.dirname(os.path.abspath(__file__))           # .../NFSU_GVR_Modern/addon/SteamOS
ADDON = os.path.dirname(HERE)                                 # .../NFSU_GVR_Modern/addon
TOP   = os.path.dirname(ADDON)                                # .../NFSU_GVR_Modern (the ISOs go here)
PKG   = os.path.join(TOP, "NFSU_GVR_Portable")                # downloaded from iGThomas's GitHub release
sys.dont_write_bytecode = True
L = None                                                      # nfsu_gvr_linux, loaded by ensure_package()

# The upstream package this add-on was built and tested against (pinned + checksum-verified).
PKG_URL = "https://github.com/iGThomas/NFSU_GVR/releases/download/v2.2/NFSU_GVR_Portable-2.2.zip"
PKG_SHA = "231584a119c90e1a2b19af778018c7411da754f25ad9bb09cf55e0a85d6830cc"
DISC_IDS = {"NFSUG1_1_027_1": 1, "NFSUG1_1_027_2": 2}

APP_NAME = "NFS Underground GVR"
def say(m): print("\n==> " + m, flush=True)
def die(m): print("\n!!! " + m, flush=True); sys.exit(1)

# --------------------------------------------------------------------------- package + discs
def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def _download(url, dst):
    tmp = dst + ".part"
    if shutil.which("curl"):
        if subprocess.run(["curl", "-L", "--fail", "--retry", "3", "-#", "-o", tmp, url]).returncode != 0:
            die("Download failed - check the internet connection and run this again.")
    else:
        import urllib.request
        with urllib.request.urlopen(url) as r, open(tmp, "wb") as o: shutil.copyfileobj(r, o, 1 << 20)
    os.replace(tmp, dst)

def ensure_package():
    """Download + unpack iGThomas's NFSU_GVR_Portable (if needed) and lay the Linux add-on over it."""
    global L
    if not os.path.isfile(os.path.join(PKG, "Install-NFSU-GVR-Portable.ps1")):
        say("Getting the NFSU GVR Portable package (v2.2, by iGThomas) from GitHub - about 150 MB")
        dl = os.path.join(TOP, "_download"); os.makedirs(dl, exist_ok=True)
        z = os.path.join(dl, os.path.basename(PKG_URL))
        if not (os.path.exists(z) and _sha256(z) == PKG_SHA): _download(PKG_URL, z)
        if _sha256(z) != PKG_SHA:
            os.remove(z); die("The downloaded package does not match the tested release. Run this again.")
        print("    checksum OK - unpacking", flush=True)
        tmp = os.path.join(dl, "unpack"); shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(z) as zf:
            for i in zf.infolist():
                name = i.filename.replace("\\", "/")                # the zip was made on Windows
                parts = [x for x in name.split("/") if x]
                if not parts or any(x in (".", "..") for x in parts) or ":" in parts[0]:
                    continue                                       # never write outside the folder
                out = os.path.join(tmp, *parts)
                if name.endswith("/"): os.makedirs(out, exist_ok=True); continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with zf.open(i) as src, open(out, "wb") as dst: shutil.copyfileobj(src, dst, 1 << 20)
        inner = os.path.join(tmp, "NFSU_GVR_Portable")
        shutil.rmtree(PKG, ignore_errors=True)
        shutil.move(inner if os.path.isdir(inner) else tmp, PKG)
        shutil.rmtree(dl, ignore_errors=True)
    # the add-on's Linux installer/launcher lives inside the package (it finds the runtimes there)
    dst = os.path.join(PKG, "Linux"); os.makedirs(dst, exist_ok=True)
    for f in os.listdir(os.path.join(ADDON, "Linux")):
        shutil.copy2(os.path.join(ADDON, "Linux", f), os.path.join(dst, f))
    sys.path.insert(0, dst)
    import nfsu_gvr_linux
    L = nfsu_gvr_linux

def _volume_id(path):
    try:
        with open(path, "rb") as f:
            f.seek(16 * 2048); d = f.read(2048)
        return d[40:72].decode("ascii", "replace").strip() if d[1:6] == b"CD001" else ""
    except OSError:
        return ""

DISC_PAGE = "https://archive.org/details/nfsug_gvr"

def _downloads_dir():
    try:
        d = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True).stdout.strip()
        if d and os.path.isdir(d) and os.path.realpath(d) != os.path.realpath(os.path.expanduser("~")): return d
    except OSError:
        pass
    d = os.path.expanduser("~/Downloads")
    return d if os.path.isdir(d) else None

def _scan_discs(dirs):
    """Disc images in dirs, recognised by volume label. A file a browser is still writing is skipped."""
    found = {}
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "*.iso")) + glob.glob(os.path.join(d, "*.ISO"))):
            if os.path.exists(p + ".part"): continue                       # Firefox: still downloading
            n = DISC_IDS.get(_volume_id(p))
            if n and n not in found: found[n] = p
    for n, marker in ((1, "data1.hdr"), (2, "data3.cab")):
        d = os.path.join(TOP, "Disc%d" % n)
        if n not in found and os.path.isfile(os.path.join(d, marker)): found[n] = d
    return found

def find_discs():
    """Find Disc 1 + 2 here or in Downloads. If missing, open the archive.org page and wait until
    the user's own downloads have finished (the user downloads them; this only watches)."""
    dirs = [TOP]; dl = _downloads_dir()
    if dl and os.path.realpath(dl) != os.path.realpath(TOP): dirs.append(dl)
    print("    looking in: " + "  and  ".join(dirs), flush=True)
    found = _scan_discs(dirs)
    if 1 not in found or 2 not in found:
        need = [n for n, k in (("nfsug1_1-disc1.iso", 1), ("nfsug1_1-disc2.iso", 2)) if k not in found]
        print("\n    The game discs are not here yet. Opening the archive.org page in your browser...\n"
              "    Download:  %s   (you don't need nfsug-recovery.iso or the big zip)\n"
              "    Leave them in your Downloads folder - setup continues by itself when they have finished.\n"
              "    (Ctrl+C stops waiting.)" % "  and  ".join(need), flush=True)
        try:
            subprocess.Popen(["xdg-open", DISC_PAGE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            print("    Could not open a browser - go to " + DISC_PAGE, flush=True)
        sizes, last, t0 = {}, "", time.time()
        try:
            while True:
                time.sleep(5)
                found = _scan_discs(dirs)
                # also require the size to have stopped changing, for browsers that write in place
                stable = {}
                for n, p in found.items():
                    sz = os.path.getsize(p) if os.path.isfile(p) else -1
                    if sizes.get(n) == (p, sz): stable[n] = p
                    sizes[n] = (p, sz)
                if 1 in stable and 2 in stable: found = stable; break
                msg = "    waiting... Disc 1: %s   Disc 2: %s" % ("found" if 1 in stable else "not yet", "found" if 2 in stable else "not yet")
                if msg != last: print(msg, flush=True); last = msg
                if time.time() - t0 > 3 * 3600: die("Gave up waiting after 3 hours. Run this again when both discs have downloaded.")
        except KeyboardInterrupt:
            die("Stopped. Run this again when both discs have downloaded.")
    for n in (1, 2): print("    Disc %d: %s" % (n, found[n]), flush=True)
    return found[1], found[2]

# --------------------------------------------------------------------------- Steam discovery
def steam_root():
    for p in ("~/.local/share/Steam", "~/.steam/steam", "~/.steam/root"):
        p = os.path.realpath(os.path.expanduser(p))
        if os.path.isdir(os.path.join(p, "steamapps")): return p
    die("Steam was not found in ~/.local/share/Steam")

def libraries(root):
    libs = [root]
    vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
    if os.path.exists(vdf):
        for m in re.finditer(r'"path"\s+"([^"]+)"', open(vdf, encoding="utf-8", errors="replace").read()):
            p = m.group(1).replace("\\\\", "\\")
            if os.path.isdir(p) and p not in libs: libs.append(p)
    return libs

def find_proton(root, want=None):
    """-> (folder, compat-tool internal name). Prefers Proton Experimental, then the newest Valve Proton, then GE-Proton."""
    cands = []
    for d in glob.glob(os.path.join(root, "compatibilitytools.d", "*")):
        vdf = os.path.join(d, "compatibilitytool.vdf")
        # UMU-Proton only works when started by umu-launcher (its protonfixes crash otherwise)
        if "umu" in os.path.basename(d).lower(): continue
        if os.path.exists(os.path.join(d, "proton")) and os.path.exists(vdf):
            m = re.search(r'"compat_tools"\s*\{\s*"([^"]+)"', open(vdf, errors="replace").read())
            if m: cands.append((1, os.path.basename(d), d, m.group(1)))       # GE-Proton etc: last choice
    for lib in libraries(root):
        for d in glob.glob(os.path.join(lib, "steamapps", "common", "Proton*")):
            if not os.path.exists(os.path.join(d, "proton")): continue
            b = os.path.basename(d)
            if "Experimental" in b: cands.append((3, b, d, "proton_experimental"))
            else:
                m = re.match(r"Proton (\d+)\.(\d+)", b)
                if m and "Hotfix" not in b: cands.append((2, "%03d.%03d" % (int(m.group(1)), int(m.group(2))), d, "proton_%s" % m.group(1)))
    if want:
        cands = [c for c in cands if want.lower() in (os.path.basename(c[2]) + " " + c[3]).lower()]
    if not cands:
        die("No Proton found. In Steam (Game Mode) install 'Proton Experimental' from the Library "
            "(Tools section), or run any Windows game once, then run this again.")
    cands.sort(key=lambda c: (c[0], c[1]))
    _, _, d, name = cands[-1]
    return d, name

def find_runtime(root):
    for lib in libraries(root):
        p = os.path.join(lib, "steamapps", "common", "SteamLinuxRuntime_sniper", "_v2-entry-point")
        if os.path.exists(p): return p
    return None

def shortcut_appid(exe_q, name):
    return (zlib.crc32((exe_q + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000

# --------------------------------------------------------------------------- binary VDF (shortcuts.vdf)
def bvdf_load(b, p=0):
    d = {}
    while True:
        t = b[p]; p += 1
        if t == 8: return d, p
        e = b.index(b"\0", p); k = b[p:e].decode("utf-8", "replace"); p = e + 1
        if t == 0: d[k], p = bvdf_load(b, p)
        elif t == 1: e = b.index(b"\0", p); d[k] = b[p:e].decode("utf-8", "replace"); p = e + 1
        elif t == 2: d[k] = struct.unpack_from("<I", b, p)[0]; p += 4
        else: raise ValueError("unknown vdf type %d" % t)
def bvdf_dump(d):
    o = bytearray()
    for k, v in d.items():
        kb = k.encode("utf-8") + b"\0"
        if isinstance(v, dict): o += b"\0" + kb + bvdf_dump(v)
        elif isinstance(v, int): o += b"\2" + kb + struct.pack("<I", v & 0xFFFFFFFF)
        else: o += b"\1" + kb + str(v).encode("utf-8") + b"\0"
    return bytes(o + b"\x08")

def add_shortcut(root, appid, exe, start_dir, icon, launch_opts):
    users = [d for d in glob.glob(os.path.join(root, "userdata", "*")) if os.path.basename(d) not in ("0", "anonymous") and os.path.isdir(d)]
    if not users: die("No Steam user found - log in to Steam once first.")
    for u in users:
        cfg = os.path.join(u, "config"); os.makedirs(cfg, exist_ok=True)
        f = os.path.join(cfg, "shortcuts.vdf")
        data = {"shortcuts": {}}
        if os.path.exists(f) and os.path.getsize(f) > 2:
            shutil.copy2(f, f + ".bak-nfsu-gvr")
            raw = open(f, "rb").read(); data, _ = bvdf_load(raw, 0)
            data = data if "shortcuts" in data else {"shortcuts": {}}
        sc = data["shortcuts"]
        for k in [k for k, v in sc.items() if isinstance(v, dict) and (v.get("appid") == appid or v.get("AppName") == APP_NAME)]:
            del sc[k]
        idx = str(max([int(k) for k in sc if k.isdigit()] + [-1]) + 1)
        sc[idx] = {"appid": appid, "AppName": APP_NAME, "Exe": '"%s"' % exe, "StartDir": '"%s"' % start_dir,
                   "icon": icon, "ShortcutPath": "", "LaunchOptions": launch_opts, "IsHidden": 0,
                   "AllowDesktopConfig": 1, "AllowOverlay": 1, "OpenVR": 0, "Devkit": 0, "DevkitGameID": "",
                   "DevkitOverrideAppID": 0, "LastPlayTime": 0, "FlatpakAppID": "", "tags": {}}
        out = {"shortcuts": dict(sorted(sc.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 1 << 30))}
        open(f, "wb").write(bvdf_dump(out))
        print("    shortcut added for Steam user " + os.path.basename(u))

def set_compat_tool(root, appid, tool):
    f = os.path.join(root, "config", "config.vdf")
    if not os.path.exists(f): return False
    s = open(f, encoding="utf-8", errors="replace").read()
    shutil.copy2(f, f + ".bak-nfsu-gvr")
    s = re.sub(r'\n(\s*)"%d"\s*\{[^{}]*\}' % appid, "", s)                      # drop an old entry
    if tool is None:                                                         # native shortcut: no Proton mapping
        open(f, "w", encoding="utf-8").write(s); return True
    entry = '\n\t\t\t\t\t"%d"\n\t\t\t\t\t{\n\t\t\t\t\t\t"name"\t\t"%s"\n\t\t\t\t\t\t"config"\t\t""\n\t\t\t\t\t\t"priority"\t\t"250"\n\t\t\t\t\t}' % (appid, tool)
    m = re.search(r'"CompatToolMapping"\s*\{', s)
    if m: s = s[:m.end()] + entry + s[m.end():]
    else:
        m = re.search(r'"Steam"\s*\{', s)
        if not m: return False
        s = s[:m.end()] + '\n\t\t\t\t"CompatToolMapping"\n\t\t\t\t{' + entry + '\n\t\t\t\t}' + s[m.end():]
    open(f, "w", encoding="utf-8").write(s)
    return True

def steam_running(): return subprocess.run(["pgrep", "-x", "steam"], capture_output=True).returncode == 0

# --------------------------------------------------------------------------- main
def stop_steam():
    if steam_running():
        print("    closing Steam ...", flush=True)
        subprocess.run(["steam", "-shutdown"], capture_output=True)
        for _ in range(60):
            if not steam_running(): break
            time.sleep(1)
        if steam_running(): die("Steam did not close - quit it (Steam menu > Exit) and run this again.")
        time.sleep(3)                                  # let Steam finish writing its own files

def check_shortcut(root, appid):
    ok = True
    for u in glob.glob(os.path.join(root, "userdata", "*", "config", "shortcuts.vdf")):
        d, _ = bvdf_load(open(u, "rb").read(), 0)
        for v in d.get("shortcuts", {}).values():
            if isinstance(v, dict) and (v.get("appid") == appid or v.get("AppName") == APP_NAME):
                good = v.get("Exe", "").endswith('play-nfsu-gvr.sh"')
                ok = ok and good
                print("    %s  Target: %s" % ("OK " if good else "BAD", v.get("Exe")))
    return ok

def fix_shortcut():
    root = steam_root()
    appid = shortcut_appid('"%s"' % APP_NAME, APP_NAME)
    prefix = os.path.join(root, "steamapps", "compatdata", str(appid))
    gamedir = os.path.join(prefix, "pfx", "drive_c", "Games", "NFSU_GVR")
    if not os.path.isfile(os.path.join(gamedir, "GvrLaunch.exe")):
        die("The game is not installed yet - run  bash Install-SteamOS.sh  first.")
    say("Pointing the '%s' shortcut at the launcher script" % APP_NAME)
    script = L.write_launcher(L.load_conf(types.SimpleNamespace(prefix=prefix)), gamedir)
    stop_steam()
    add_shortcut(root, appid, script, gamedir, os.path.join(gamedir, "NFSU_GVR.ico"), "")
    set_compat_tool(root, appid, None)
    ok = check_shortcut(root, appid)
    subprocess.Popen(["setsid", "steam"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if ok:
        say("Done. Steam is restarting. In the game's Properties the Target should now end in play-nfsu-gvr.sh.")
    else:
        die("The shortcut still does not point at the script. Send me this output.")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--width", type=int, default=1920); ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--proton", help="part of the Proton name to use, e.g. 'Experimental' or 'GE-Proton10'")
    ap.add_argument("--no-shortcut", action="store_true"); ap.add_argument("--no-widescreen", action="store_true")
    ap.add_argument("--proton-shortcut", action="store_true",
                    help="old style shortcut: Steam runs GvrLaunch.exe with Proton itself (default: launcher script)")
    ap.add_argument("--shortcut-only", action="store_true",
                    help="only (re)write the Steam shortcut so it starts the launcher script - no reinstall")
    ap.add_argument("--diagnose", action="store_true", help="start the game once with logging and write diagnose-log.txt")
    ap.add_argument("--test-log", action="store_true", help="start the game once with the game's logging on")
    ap.add_argument("--test-trace", action="store_true", help="start the game once with Wine tracing (slow)")
    a = ap.parse_args()
    if a.test_log or a.test_trace or a.diagnose or a.shortcut_only:
        if not os.path.isfile(os.path.join(PKG, "Install-NFSU-GVR-Portable.ps1")):
            die("The game is not installed yet - run  bash Install-SteamOS.sh  first.")
        ensure_package()
    if a.test_log or a.test_trace:
        prefix = os.path.join(steam_root(), "steamapps", "compatdata", str(shortcut_appid('"%s"' % APP_NAME, APP_NAME)))
        say("Starting the game (%s) - close it normally when you are done" % ("logging on" if a.test_log else "Wine tracing on, slow"))
        L.cmd_run(types.SimpleNamespace(prefix=prefix, runner=None, proton=None, win32=False, log=a.test_log, trace=a.test_trace))
    if a.diagnose:
        prefix = os.path.join(steam_root(), "steamapps", "compatdata", str(shortcut_appid('"%s"' % APP_NAME, APP_NAME)))
        r = L.Runner(L.load_conf(types.SimpleNamespace(prefix=prefix)))
        say("Starting the game for 60 seconds with logging - close any error box, then wait")
        L.diagnose(r, os.path.join(TOP, "diagnose-log.txt")); return

    if a.shortcut_only:
        fix_shortcut(); return

    if os.environ.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope":
        die("Please run this from Desktop Mode (Steam button > Power > Switch to Desktop).")
    say("Looking for the two disc images")
    disc1, disc2 = find_discs()

    root = steam_root()
    proton, tool = find_proton(root, a.proton)
    runtime = find_runtime(root)
    ensure_package()
    say("Steam: %s\n    Proton: %s  (%s)\n    Runtime: %s" % (root, proton, tool, runtime or "not found - running Proton directly"))

    # The shortcut's appid decides which prefix Steam uses (steamapps/compatdata/<appid>), so install
    # straight into that prefix: Steam will then launch the game with .NET 1.1 already in place.
    compat_root = os.path.join(root, "steamapps", "compatdata")
    # (the exe path lives inside the prefix, so the id is derived from the name alone and written into
    #  shortcuts.vdf explicitly - Steam uses the stored id)
    appid = shortcut_appid('"%s"' % APP_NAME, APP_NAME)
    prefix = os.path.join(compat_root, str(appid))
    exe = os.path.join(prefix, "pfx", "drive_c", "Games", "NFSU_GVR", "GvrLaunch.exe")
    # a prefix left behind by a run that failed before Wine set it up is useless: start it clean
    if os.path.isdir(prefix) and not os.path.isdir(os.path.join(prefix, "pfx", "drive_c")):
        print("    removing the unfinished prefix from an earlier attempt"); shutil.rmtree(prefix, ignore_errors=True)
    os.makedirs(prefix, exist_ok=True)
    conf = {"runner": "proton", "proton": proton, "prefix": prefix, "runtime": runtime, "steam_appid": appid}
    L.save_conf(conf)

    say("Installing the game and all runtimes into the Proton prefix (10-20 minutes, mostly .NET 1.1)")
    args = types.SimpleNamespace(prefix=prefix, runner="proton", proton=proton, win32=False, disc1=disc1, disc2=disc2,
                                 width=a.width, height=a.height, no_widescreen=a.no_widescreen, skip_dotnet=False,
                                 shell_wined3d=False, force=False)
    L.cmd_install(args)
    r = L.Runner(L.load_conf(types.SimpleNamespace(prefix=prefix)))
    if not (L.dotnet_present(r) and L._real_mscoree(os.path.join(L._sys32(r), "mscoree.dll"))):
        die(".NET Framework 1.1 did not install into the Proton prefix, so the game cannot start.\n"
            "    Try again with another Proton:  bash Install-SteamOS.sh --proton Experimental   (or --proton GE-Proton)\n"
            "    and send me the output if it still fails.")

    if a.no_shortcut:
        say("Done (no Steam shortcut). Game: " + exe); return
    say("Adding '%s' to Steam (Steam will restart)" % APP_NAME)
    stop_steam()
    icon = os.path.join(os.path.dirname(exe), "NFSU_GVR.ico")
    if a.proton_shortcut:
        add_shortcut(root, appid, exe, os.path.dirname(exe), icon, 'WINEDLLOVERRIDES="%s" DXVK_FRAME_RATE=60 %%command%%' % L.CLR_OVERRIDES)
        if not set_compat_tool(root, appid, tool):
            print("    (could not set Proton automatically: in the game's Properties > Compatibility, tick 'Force' and pick Proton)")
    else:
        # Steam starts our launcher script, which runs Proton exactly the way the installer and
        # --diagnose do (same Proton, Steam Linux Runtime, .NET 1.1 settings). Proven to reach the race.
        script = L.write_launcher(L.load_conf(types.SimpleNamespace(prefix=prefix)), os.path.dirname(exe))
        add_shortcut(root, appid, script, os.path.dirname(script), icon, "")
        set_compat_tool(root, appid, None)          # a native script must NOT be run through Proton
        check_shortcut(root, appid)
    subprocess.Popen(["setsid", "steam"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say("ALL DONE. Switch back to Game Mode: '%s' is in your Library under Non-Steam.\n"
        "    Controls: A = select / e-brake, B = back / nitrous, RT/LT = gas/brake, Menu = start.\n"
        "    Settings (resolution, buttons): %s" % (APP_NAME, os.path.join(os.path.dirname(exe), "gvr_settings.ini")))

if __name__ == "__main__":
    main()
