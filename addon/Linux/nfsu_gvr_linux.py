#!/usr/bin/env python3
"""
nfsu_gvr_linux.py - install and run NFS Underground GlobalVR (arcade) on Linux with Proton/Wine.

It does natively, in Python, what Install-NFSU-GVR-Portable.ps1 does on Windows:
  * reads the two discs straight from the ISO files (no mounting) or from extracted folders,
  * unpacks the InstallShield cabinets (data1.hdr + data1..3.cab) itself - no unshield needed,
  * builds the same portable layout inside a Wine/Proton prefix at C:\\Games\\NFSU_GVR,
  * repoints the arcade paths (batch files + the shell's GVRD containers),
  * deploys the SQLite backend, card emulator, input/sound DLLs, fonts and gvr_settings.ini,
  * installs .NET Framework 1.1 SP1 into the prefix (the game REQUIRES the real CLR 1.1),
  * optionally applies the Hor+ widescreen patch and sets your native resolution.

Runners (pick with --runner, default: umu if installed, else wine):
  umu     umu-launcher (Proton outside Steam; same thing Lutris/Heroic use)   <- recommended
  proton  a Proton build directly (--proton /path/to/GE-Proton10-x)
  wine    system Wine (add --win32 for a 32-bit prefix: the classic .NET 1.1 route)

Usage:
  python3 nfsu_gvr_linux.py install --disc1 nfsug1_1-disc1.iso --disc2 nfsug1_1-disc2.iso
  python3 nfsu_gvr_linux.py run
  python3 nfsu_gvr_linux.py widescreen [--revert] [--width W --height H]
  python3 nfsu_gvr_linux.py dotnet          # (re)try only the .NET 1.1 step
Common options: --prefix DIR (default ~/Games/nfsu-gvr), --runner, --proton DIR
Run any command with -h for details.
"""
import argparse, hashlib, json, os, re, shutil, struct, subprocess, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)                      # the NFSU_GVR_Portable folder
CONF_NAME = "nfsu_gvr_linux.json"
ROOT_WIN = r"C:\Games\NFSU_GVR"

def log(m): print("[nfsu-gvr] " + m, flush=True)
def warn(m): print("[nfsu-gvr] WARN: " + m, flush=True)
def die(m): print("[nfsu-gvr] ERROR: " + m, file=sys.stderr, flush=True); sys.exit(1)

# =============================================================================== ISO 9660
class Iso:
    """Minimal ISO-9660 reader: enough to pull the cabinet files from the root directory."""
    def __init__(self, path):
        self.f = open(path, "rb")
        self.f.seek(16 * 2048); pvd = self.f.read(2048)
        if pvd[1:6] != b"CD001": raise ValueError(path + " is not an ISO-9660 image")
        root = pvd[156:156 + 34]
        self.entries = self._dir(struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0])
    def _dir(self, lba, size):
        self.f.seek(lba * 2048); data = self.f.read(size); out = {}; p = 0
        while p < len(data):
            n = data[p]
            if n == 0: p = (p // 2048 + 1) * 2048; continue
            rec = data[p:p + n]; nl = rec[32]; name = rec[33:33 + nl].decode("latin1")
            if not rec[25] & 2 and name not in ("\x00", "\x01"):
                out[name.split(";")[0].rstrip(".").lower()] = (struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0])
            p += n
        return out
    def has(self, name): return name.lower() in self.entries
    def extract(self, name, dest):
        lba, size = self.entries[name.lower()]
        self.f.seek(lba * 2048)
        with open(dest, "wb") as o:
            while size:
                b = self.f.read(min(size, 16 << 20)); o.write(b); size -= len(b)

def find_ci(folder, name):
    for n in os.listdir(folder):
        if n.lower() == name.lower(): return os.path.join(folder, n)
    return None

def stage_disc(src, names, dest):
    """Copy (or extract from an ISO) the named root files of a disc into dest."""
    os.makedirs(dest, exist_ok=True)
    if os.path.isdir(src):
        for n in names:
            p = find_ci(src, n)
            if not p: die("%s not found in %s" % (n, src))
            t = os.path.join(dest, n)
            if not os.path.exists(t) or os.path.getsize(t) != os.path.getsize(p):
                try: os.link(p, t)
                except OSError: shutil.copyfile(p, t)
    else:
        iso = Iso(src)
        for n in names:
            if not iso.has(n): die("%s not found in %s - wrong disc?" % (n, src))
            log("  reading %s from %s" % (n, os.path.basename(src)))
            iso.extract(n, os.path.join(dest, n))

# =============================================================================== InstallShield
WANTED_GROUPS = {"GvrGame", "GvrRoot", "GVR", "Plus", "PlusScripts", "SharedDlls", "Fonts"}

class Cab:
    """Reader for the InstallShield 6 cabinets on the GVR discs (same output layout as `unshield x`)."""
    def __init__(self, folder):
        self.d = folder
        h = self.h = open(os.path.join(folder, "data1.hdr"), "rb").read()
        U = lambda o: struct.unpack_from("<I", h, o)[0]
        if h[:4] != b"ISc(": raise ValueError("data1.hdr is not an InstallShield header")
        c = self.c = U(12)
        fto, dircount, filecount, fto2 = U(c + 0xc), U(c + 0x1c), U(c + 0x28), U(c + 0x2c)
        tab = [U(c + fto + 4 * i) for i in range(dircount + filecount)]
        dirs = [self._s(c + fto + tab[i]) for i in range(dircount)]
        self.files = []
        for i in range(filecount):
            p = c + fto + fto2 + i * 0x57
            fl = struct.unpack_from("<H", h, p)[0]
            exp, comp, off = struct.unpack_from("<QQQ", h, p + 2)
            md5 = h[p + 26:p + 42]
            name = self._s(c + fto + U(p + 58)); di = struct.unpack_from("<H", h, p + 62)[0]
            vol = struct.unpack_from("<H", h, p + 85)[0]
            link_prev, link_flags = U(p + 76), h[p + 84]
            self.files.append(dict(i=i, flags=fl, exp=exp, comp=comp, off=off, md5=md5, name=name,
                                   dir=dirs[di] if di < len(dirs) else "", vol=vol,
                                   link=link_prev if link_flags & 1 else None))
        self.groups = []; seen = set()
        for k in range(71):
            o = U(c + 0x3e + 4 * k)
            while o and o not in seen:
                seen.add(o); _, desc, nxt = struct.unpack_from("<III", h, c + o)
                d = c + desc; gname = self._s(c + U(d)); q = d + 4 + 0x12
                self.groups.append((gname, U(q), U(q + 4))); o = nxt
        self._vh = {}
    def _s(self, o):
        e = self.h.index(b"\0", o); return self.h[o:e].decode("latin1")
    def _vol(self, v):
        if v not in self._vh:
            with open(os.path.join(self.d, "data%d.cab" % v), "rb") as f: b = f.read(0x14 + 0x40)
            x = struct.unpack_from("<16I", b, 0x14)
            self._vh[v] = dict(last=x[3], ffo=x[4], ffe=x[6], ffc=x[8], lfo=x[10], lfe=x[12], lfc=x[14])
        return self._vh[v]
    def _raw(self, fd):
        comp = fd["flags"] & 4; need = fd["comp"] if comp else fd["exp"]
        if need == 0: return b""
        v = fd["vol"]; hv = self._vol(v); parts = []; got = 0
        if fd["i"] == hv["last"] and hv["lfo"]: off, avail = hv["lfo"], (hv["lfc"] if comp else hv["lfe"])
        else: off, avail = fd["off"], need
        while True:
            with open(os.path.join(self.d, "data%d.cab" % v), "rb") as f:
                f.seek(off); b = f.read(min(avail, need - got))
            if not b: raise IOError("cabinet volume %d is truncated" % v)
            parts.append(b); got += len(b)
            if got >= need: return b"".join(parts)
            v += 1; hv = self._vol(v); off, avail = hv["ffo"], (hv["ffc"] if comp else hv["ffe"])
    def data(self, fd):
        if fd.get("link") is not None: return self.data(self.files[fd["link"]])   # shares another file's data
        if fd["flags"] & 2: raise IOError("obfuscated file not supported: " + fd["name"])
        r = self._raw(fd)
        if fd["flags"] & 4:
            out = []; p = 0
            while p < len(r):
                n = struct.unpack_from("<H", r, p)[0]; p += 2
                out.append(zlib.decompressobj(-15).decompress(r[p:p + n])); p += n
            r = b"".join(out)
        if fd["exp"] == 0: r = b""
        if len(r) != fd["exp"]: raise IOError("size mismatch for " + fd["name"])
        if any(fd["md5"]) and hashlib.md5(r).digest() != fd["md5"]: raise IOError("MD5 mismatch for " + fd["name"])
        return r
    def extract_all(self, out):
        n = 0
        for gname, first, last in self.groups:
            if gname not in WANTED_GROUPS: continue         # setup-engine files are not needed
            gdir = gname.replace("<", "[").replace(">", "]")
            for i in range(first, last + 1):
                fd = self.files[i]
                if fd["flags"] & 8 or not fd["name"]: continue
                sub = fd["dir"].replace("\\", "/").strip("/")
                t = os.path.join(out, gdir, sub, fd["name"]); os.makedirs(os.path.dirname(t), exist_ok=True)
                with open(t, "wb") as o: o.write(self.data(fd))
                n += 1
                if n % 100 == 0: log("  ... %d files" % n)
        return n

# =============================================================================== helpers
def copy_contents(src, dst):
    if not os.path.isdir(src): return
    os.makedirs(dst, exist_ok=True)
    for n in os.listdir(src):
        s, d = os.path.join(src, n), os.path.join(dst, n)
        # merge case-insensitively, as Windows would
        ex = find_ci(dst, n)
        if ex: d = ex
        if os.path.isdir(s): copy_contents(s, d)
        else: shutil.copy2(s, d)

def win_join(*a): return "\\".join(x.strip("\\") for x in a)

def set_ini_resolution(ini, w, h):
    out = []; sec = ""
    for line in open(ini, encoding="latin1").read().splitlines():
        t = line.strip(); m = re.match(r"^\[(.+)\]$", t)
        if m: sec = m.group(1)
        elif sec in ("Display", "Race", "Shell"):
            if re.match(r"^Width\s*=", t): out.append("Width=%d" % w); continue
            if re.match(r"^Height\s*=", t): out.append("Height=%d" % h); continue
        out.append(line)
    open(ini, "w", encoding="latin1", newline="\r\n").write("\n".join(out) + "\n")

def native_resolution():
    try:
        o = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=5).stdout
        prim = [l for l in o.splitlines() if " connected primary " in l] or [l for l in o.splitlines() if " connected " in l]
        for l in prim:
            m = re.search(r"(\d+)x(\d+)\+\d+\+\d+", l)
            if m: return int(m.group(1)), int(m.group(2))
    except Exception: pass
    return None

# GVRD v5 container path repointing (port of Patch-GvrdContent)
def patch_gvrd(path, subs, targets):
    d = open(path, "rb").read()
    if d[:4] != b"GVRD" or struct.unpack_from("<I", d, 4)[0] != 5: warn(os.path.basename(path) + " is not GVRD v5 - skipped"); return
    count, data_start = struct.unpack_from("<I", d, 12)[0], struct.unpack_from("<I", d, 24)[0]
    idx = [struct.unpack_from("<4I", d, 0x20 + i * 16) for i in range(count)]
    by_off = sorted(idx, key=lambda e: e[3]); recs = {}; n = 0
    for e in by_off:
        size, off = e[2], e[3]; raw = d[off:off + size]
        if size >= 17:
            sl = struct.unpack_from("<I", raw, 8)[0]
            if 0 < sl and sl + 16 < size and raw[16 + sl] == 0:
                s = raw[16:16 + sl].decode("latin1")
                if not any(s.lower().startswith(t.lower()) for t in targets):
                    new = s
                    for pat, rep in subs: new = re.sub(pat, lambda m, r=rep: r, new, flags=re.I)
                    if new != s:
                        b = new.encode("latin1")
                        raw = struct.pack("<4I", 16 + len(b) + 1, e[1], len(b), len(b)) + b + b"\0"; n += 1
        recs[e[1]] = raw
    if not n: log("  %s - nothing to repoint" % os.path.basename(path)); return
    hdr = bytearray(d[:0x20]); pos = data_start; new_idx = {}
    for e in by_off: new_idx[e[1]] = (len(recs[e[1]]), pos); pos += len(recs[e[1]])
    body = b"".join(struct.pack("<4I", e[0], e[1], *new_idx[e[1]]) for e in idx)
    if 0x20 + len(body) != data_start: warn(os.path.basename(path) + " index size mismatch - left untouched"); return
    open(path, "wb").write(bytes(hdr) + body + b"".join(recs[e[1]] for e in by_off))
    log("  repointed %d path record(s) in %s" % (n, os.path.basename(path)))

# =============================================================================== widescreen
WS_SHA_ORIG = "023a61ef74e86dcd5613016810af6da0fbcf6e4e6104943796b098e3bd468be1"
WS_SHA_PATCHED = "ebda78dae5fa8100f3c9da37f424144eb22c66057bde8198dbb326485034ac9a"
WS_PATCHES = [  # (file offset, original, patched) - see Widescreen/Apply-Widescreen.ps1 for the explanation
    (0x248, "D04F2F00", "00502F00"),
    (0x1CE5DF, "D84C241C", "90909090"),
    (0x3B871C, "2EBA683F", "C9269B3F"),
    (0x1CE693, "8B4C2428D9E0", "E9B0EF090090"),
    (0x1CE6CF, "D95F0C33FF", "E9FC781200"),
    (0x26D648, "CC" * 53, "D9E08B47044883F804772183F802741CDB056C867B00DB0568867B00D80DA4557000DEF9D84C2428D95C24288B4C2428E91C10F6FF"),
    (0x2F5FD0, "00" * 46, "8B47044883F804771B83F8027416DB056C867B00DB0568867B00D80DA4557000DEF9DEC9D95F0C33FFE9D686EDFF"),
]
def widescreen(exe, revert=False):
    b = bytearray(open(exe, "rb").read()); sha = hashlib.sha256(b).hexdigest()
    frm, to = (2, 1) if revert else (1, 2)
    if sha == (WS_SHA_ORIG if revert else WS_SHA_PATCHED): log("widescreen patch already %s" % ("removed" if revert else "applied")); return
    for p in WS_PATCHES:
        if b[p[0]:p[0] + len(p[frm]) // 2] != bytes.fromhex(p[frm]): die("unexpected bytes at 0x%X - different exe build, nothing changed" % p[0])
    bak = exe + ".4x3-original"
    if not revert and not os.path.exists(bak): shutil.copy2(exe, bak)
    for p in WS_PATCHES: b[p[0]:p[0] + len(p[to]) // 2] = bytes.fromhex(p[to])
    open(exe, "wb").write(b)
    log("widescreen (Hor+) patch %s" % ("removed" if revert else "applied"))

# =============================================================================== runner
class Runner:
    def __init__(self, conf):
        self.c = conf; self.kind = conf["runner"]; self.prefix = conf["prefix"]
    @property
    def drive_c(self):
        return os.path.join(self.prefix, "pfx", "drive_c") if self.kind == "proton" else os.path.join(self.prefix, "drive_c")
    def env(self, extra=None):
        e = dict(os.environ)
        if self.kind == "umu":
            e["WINEPREFIX"] = self.prefix; e.setdefault("GAMEID", "umu-default")
            if self.c.get("proton"): e["PROTONPATH"] = self.c["proton"]
        elif self.kind == "proton":
            e["STEAM_COMPAT_DATA_PATH"] = self.prefix
            for s in ("~/.steam/steam", "~/.local/share/Steam", "~/.var/app/com.valvesoftware.Steam/data/Steam"):
                if os.path.isdir(os.path.expanduser(s)): e.setdefault("STEAM_COMPAT_CLIENT_INSTALL_PATH", os.path.expanduser(s)); break
            e.setdefault("STEAM_COMPAT_CLIENT_INSTALL_PATH", os.path.expanduser("~/.steam/steam"))
            if self.c.get("steam_appid"): e["SteamAppId"] = e["SteamGameId"] = str(self.c["steam_appid"])
            e.setdefault("PROTONFIXES_DISABLE", "1")    # GE/UMU protonfixes expect a Steam/umu game id and can crash
        else:
            e["WINEPREFIX"] = self.prefix
            if self.c.get("win32"): e["WINEARCH"] = "win32"
        e.setdefault("WINEDEBUG", "-all")
        if extra: e.update(extra)
        return e
    def cmd(self, args):
        if self.kind == "umu": return ["umu-run"] + args
        if self.kind == "proton":
            base = [os.path.join(self.c["proton"], "proton"), "waitforexitandrun"]
            rt = self.c.get("runtime")          # Steam Linux Runtime (sniper) entry point, as Steam itself uses
            if rt and os.path.exists(rt): base = [rt, "--verb=waitforexitandrun", "--"] + base
            return base + args
        return [self.c.get("wine") or "wine"] + args
    def run(self, args, extra=None, cwd=None, check=False, capture=False):
        r = subprocess.run(self.cmd(args), env=self.env(extra), cwd=cwd, capture_output=capture, text=capture)
        if self.kind == "wine": subprocess.run(["wineserver", "-w"], env=self.env())
        if check and r.returncode != 0: raise RuntimeError("%s exited %d" % (" ".join(args), r.returncode))
        return r
    def to_win(self, host_path):
        rel = os.path.relpath(os.path.abspath(host_path), self.drive_c)
        if rel.startswith(".."): return "Z:" + os.path.abspath(host_path).replace("/", "\\")
        return "C:\\" + rel.replace("/", "\\")
    def regedit(self, text):
        p = os.path.join(self.drive_c, "nfsu_gvr_tmp.reg")
        open(p, "w", encoding="latin1", newline="\r\n").write(text)
        self.run(["regedit", "/S", self.to_win(p)]); os.remove(p)

def load_conf(a):
    prefix = os.path.abspath(os.path.expanduser(a.prefix))
    p = os.path.join(prefix, CONF_NAME); conf = {}
    if os.path.exists(p): conf = json.load(open(p))
    conf["prefix"] = prefix
    if getattr(a, "runner", None): conf["runner"] = a.runner
    if getattr(a, "proton", None): conf["proton"] = os.path.abspath(os.path.expanduser(a.proton))
    if getattr(a, "win32", False): conf["win32"] = True
    if "runner" not in conf: conf["runner"] = "umu" if shutil.which("umu-run") else "wine"
    if conf["runner"] == "proton" and not conf.get("proton"): die("--runner proton needs --proton /path/to/Proton")
    if conf["runner"] == "umu" and not shutil.which("umu-run"): die("umu-run not found (install umu-launcher, or use --runner proton/wine)")
    if conf["runner"] == "wine" and not shutil.which(conf.get("wine") or "wine"): die("wine not found")
    return conf
def save_conf(conf):
    os.makedirs(conf["prefix"], exist_ok=True)
    json.dump(conf, open(os.path.join(conf["prefix"], CONF_NAME), "w"), indent=1)

# =============================================================================== .NET 1.1
def dotnet_present(r):
    fw = os.path.join(r.drive_c, "windows", "Microsoft.NET", "Framework", "v1.1.4322")
    return all(os.path.exists(os.path.join(fw, f)) and not _wine_stub(os.path.join(fw, f)) for f in ("mscorlib.dll", "mscorwks.dll"))

# ---- the CLR 1.1 loader ------------------------------------------------------------------------
# Wine/Proton ship their own mscoree.dll, which starts every .NET program on Wine Mono. Its version
# number is higher than .NET 1.1's, so the .NET 1.1 MSI leaves it in place - and the frontend then
# runs on Mono and crashes (STA/DragDrop error). We put the real 1.1 mscoree.dll in the 32-bit
# system folder ourselves and override mscoree to native.
MSCOREE_SIG = "1.1.4322".encode("utf-16-le")
def _real_mscoree(path):
    try: d = open(path, "rb").read()
    except OSError: return False
    return MSCOREE_SIG in d and b"Wine placeholder DLL" not in d and b"Wine builtin DLL" not in d
def _sys32(r):
    w = os.path.join(r.drive_c, "windows")
    return os.path.join(w, "syswow64") if os.path.isdir(os.path.join(w, "syswow64")) else os.path.join(w, "system32")
def _find_mscoree(folder):
    for dp, _, fs in os.walk(folder):
        for f in fs:
            if f.lower() == "mscoree.dll" and _real_mscoree(os.path.join(dp, f)): return os.path.join(dp, f)
    return None
def mscoree_cache(r): return os.path.join(r.drive_c, "Games", "NFSU_GVR", "runtime", "mscoree.dll")

def _wine_stub(path):
    """True for Wine/Proton builtin or placeholder DLLs (Proton links builtins into the prefix)."""
    if os.path.islink(path): return True
    try:
        with open(path, "rb") as f: d = f.read(4096)
    except OSError: return True
    return b"Wine placeholder DLL" in d or b"Wine builtin DLL" in d
def _find_dir_with(folder, name, check=None):
    for dp, _, fs in os.walk(folder):
        for f in fs:
            if f.lower() == name and (check is None or check(os.path.join(dp, f))): return dp
    return None

def _clr_payload(r):
    """Real .NET 1.1 SP1 files (Framework + System folders), cached in NFSU_GVR/runtime/netfx11."""
    cache = os.path.join(r.drive_c, "Games", "NFSU_GVR", "runtime", "netfx11")
    fw, sy = os.path.join(cache, "Framework"), os.path.join(cache, "System")
    if os.path.exists(os.path.join(fw, "mscorwks.dll")) and _real_mscoree(os.path.join(sy, "mscoree.dll")): return fw, sy
    adm = _find_dir_with(os.path.join(r.drive_c, "nfsu_gvr_setup"), "mscorwks.dll") and os.path.join(r.drive_c, "nfsu_gvr_setup")
    if not adm:
        log("unpacking the .NET 1.1 SP1 files (one minute)")
        dep = os.path.join(PKG, "Dependencies", "DotNet11")
        w = os.path.join(r.drive_c, "nfsu_gvr_setup", "clr"); adm = os.path.join(r.drive_c, "nfsu_gvr_setup", "clr_admin")
        shutil.rmtree(os.path.join(r.drive_c, "nfsu_gvr_setup"), ignore_errors=True); os.makedirs(w)
        shutil.copy2(os.path.join(dep, "dotnetfx.exe"), w); shutil.copy2(os.path.join(dep, "NDP1.1sp1-KB867460-X86.exe"), w)
        W, A = r.to_win(w), r.to_win(adm)
        r.run([W + "\\dotnetfx.exe", "/q", "/c", "/t:" + W])
        r.run([W + "\\NDP1.1sp1-KB867460-X86.exe", "/Xp:" + W + "\\netfxsp.msp"])
        r.run(["msiexec", "/a", W + "\\netfx.msi", "TARGETDIR=" + A, "/qn"])
        if os.path.exists(os.path.join(w, "netfxsp.msp")):
            r.run(["msiexec", "/a", A + "\\netfx.msi", "/p", W + "\\netfxsp.msp", "/qn"])
    fsrc = _find_dir_with(adm, "mscorwks.dll"); ssrc = _find_dir_with(adm, "mscoree.dll", _real_mscoree)
    if not (fsrc and ssrc):
        warn("could not unpack the .NET 1.1 files from the redistributable"); return None, None
    shutil.rmtree(cache, ignore_errors=True)
    shutil.copytree(fsrc, fw); shutil.copytree(ssrc, sy)
    shutil.rmtree(os.path.join(r.drive_c, "nfsu_gvr_setup"), ignore_errors=True)
    return fw, sy

def ensure_native_mscoree(r):
    """Make sure the CLR 1.1 really loads: replace every Wine stand-in among the .NET 1.1 files."""
    fw_src, sys_src = _clr_payload(r)
    if not fw_src: return False
    fw_dst = os.path.join(r.drive_c, "windows", "Microsoft.NET", "Framework", "v1.1.4322"); sys_dst = _sys32(r)
    fixed = []
    def differs(a, b):
        if not os.path.exists(b) or os.path.islink(b) or os.path.getsize(a) != os.path.getsize(b): return True
        return hashlib.md5(open(a, "rb").read()).digest() != hashlib.md5(open(b, "rb").read()).digest()
    # The CLR only runs with every file from ONE build (a half-finished MSI can leave RTM files next to
    # SP1 ones -> "Failed to delay load library mscorlib.dll"). So the framework folder is made identical
    # to the unpacked set, and the 32-bit system folder gets the real loader instead of Wine stand-ins.
    def walk(src, dst, recursive):
        """(source file, destination path) pairs; destination folders matched case-insensitively."""
        os.makedirs(dst, exist_ok=True)
        for f in os.listdir(src):
            sp = os.path.join(src, f)
            if os.path.isdir(sp):
                if recursive: yield from walk(sp, find_ci(dst, f) or os.path.join(dst, f), True)
            else: yield sp, (find_ci(dst, f) or os.path.join(dst, f))
    # the framework folder INCLUDING its subfolders (CONFIG\machine.config etc. - .NET 1.1 reads
    # machine.config the first time anything touches configuration, e.g. Debug.WriteLine)
    for src, dst in ((fw_src, fw_dst), (sys_src, sys_dst)):
        for s, d in walk(src, dst, src is fw_src):
            f = os.path.basename(s)
            if (src is fw_src and differs(s, d)) or (os.path.lexists(d) and _wine_stub(d)) or \
               (f.lower() == "mscoree.dll" and differs(s, d)):
                if os.path.lexists(d): os.remove(d)
                shutil.copy2(s, d); fixed.append(r.to_win(d))
    # same for copies the MSI put in the global assembly cache
    names = {f.lower(): os.path.join(fw_src, f) for f in os.listdir(fw_src)}
    for gac in ("GAC", "GAC_32"):
        top = os.path.join(r.drive_c, "windows", "assembly", gac)
        for dp, _, fs in os.walk(top):
            for f in fs:
                s = names.get(f.lower()); d = os.path.join(dp, f)
                if s and differs(s, d):
                    os.remove(d); shutil.copy2(s, d); fixed.append(r.to_win(d))
    log(".NET 1.1 files repaired: %d replaced%s" % (len(fixed), (" (" + ", ".join(os.path.basename(x) for x in fixed[:40]) + (" ..." if len(fixed) > 40 else "") + ")") if fixed else ""))
    if not os.path.exists(os.path.join(fw_dst, "mscorwks.dll")): warn("mscorwks.dll is still missing"); return False
    r.regedit("REGEDIT4\n\n[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]\n"
              "\"mscoree\"=\"native\"\n\"mscorwks\"=\"native\"\n\"fusion\"=\"native\"\n\"msvcr71\"=\"native,builtin\"\n")
    return True

def diagnose(r, out_path, seconds=60):
    """Write a report a human can read: .NET file state + a +loaddll trace of one launch."""
    L = []
    fw = os.path.join(r.drive_c, "windows", "Microsoft.NET", "Framework", "v1.1.4322")
    L.append("== Framework\\v1.1.4322 ==")
    if os.path.isdir(fw):
        for f in sorted(os.listdir(fw)):
            p = os.path.join(fw, f)
            if f.lower().endswith((".dll", ".exe")):
                try:
                    raw = open(p, "rb").read()
                    m = re.search(r"1\.1\.4322\.\d+", raw.decode("utf-16-le", "ignore")) or re.search(r"1\.1\.4322\.\d+", raw[1:].decode("utf-16-le", "ignore"))
                except OSError: m = None
                L.append("  %-28s %9s %-14s %s" % (f, os.path.getsize(p) if os.path.exists(p) else "?", m.group(0) if m else "", "WINE-STUB" if _wine_stub(p) else ""))
    else: L.append("  (missing)")
    cfgd = find_ci(fw, "CONFIG") if os.path.isdir(fw) else None
    mc = find_ci(cfgd, "machine.config") if cfgd else None
    L.append("== CONFIG\\machine.config: %s ==" % ("%d bytes" % os.path.getsize(mc) if mc else "MISSING"))
    L.append("== 32-bit system folder ==")
    for f in ("mscoree.dll", "msvcr71.dll", "msvcp71.dll", "fusion.dll"):
        p = os.path.join(_sys32(r), f)
        L.append("  %-14s %s" % (f, "missing" if not os.path.lexists(p) else ("NET-1.1" if _real_mscoree(p) else ("WINE-STUB" if _wine_stub(p) else "native"))))
    for reg in ("system.reg", "user.reg"):
        p = os.path.join(os.path.dirname(r.drive_c), reg)
        if os.path.exists(p):
            txt = open(p, encoding="latin1").read()
            for m in re.finditer(r"^\[[^\]]*(NETFramework|DllOverrides)[^\]]*\][^\[]*", txt, re.M | re.I): L.append(m.group(0).strip())
    L.append("== GAC (System.Windows.Forms 1.1): %s ==" % ("present" if _gac_ok(r) else "MISSING"))
    sysreg = os.path.join(os.path.dirname(r.drive_c), "system.reg")
    if os.path.exists(sysreg):
        txt = open(sysreg, encoding="latin1").read()
        hits = re.findall(r"^\[Software\\\\(?:Wow6432Node\\\\)?(?:Gvr|GlobalVR|GVRShell)[^\]]*\]", txt, re.M | re.I)
        L.append("== arcade registry keys in the prefix: %d ==" % len(hits))
        L += hits[:12]
    ml = os.path.join(r.drive_c, "Games", "NFSU_GVR", "runtime", "netfx_install.log")
    if os.path.exists(ml):
        t = open(ml, "rb").read().decode("utf-16-le", "replace") if open(ml, "rb").read(2) == b"\xff\xfe" else open(ml, encoding="latin1").read()
        L.append("== netfx_install.log (errors) ==")
        L += [l for l in t.splitlines() if re.search(r"return value 3|error|failed|1603", l, re.I)][-60:]
        L.append("== launch trace (%ds) ==" % seconds)
    root = os.path.join(r.drive_c, "Games", "NFSU_GVR")
    clr_registry(r)                                   # also stops the JIT-debugger dialogs
    gvr_registry(r, ROOT_WIN)                         # make sure the arcade keys are there
    ini = os.path.join(root, "gvr_settings.ini"); ini_txt = open(ini, encoding="latin1", newline="").read()
    open(ini, "w", encoding="latin1", newline="").write(re.sub(r"(?im)^(\s*Log\s*=\s*)\w+", r"\g<1>true", ini_txt))
    logdir = os.path.join(root, "LOG")
    if os.path.isdir(logdir):
        for f in os.listdir(logdir):
            if f.lower().endswith(".log"): os.remove(os.path.join(logdir, f))
    env = r.env({"DXVK_FRAME_RATE": "60", "WINEDLLOVERRIDES": CLR_OVERRIDES, "WINEDEBUG": "+loaddll,+reg,warn+file,+seh,err+all,fixme-all",
                 "PROTON_LOG": "0"})
    try:
        p = subprocess.run(r.cmd([ROOT_WIN + "\\GvrLaunch.exe"]), env=env, cwd=root, capture_output=True, text=True,
                           errors="replace", timeout=seconds)
        trace = (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        trace = ((e.stdout or b"").decode("latin1") if isinstance(e.stdout, bytes) else (e.stdout or "")) + \
                ((e.stderr or b"").decode("latin1") if isinstance(e.stderr, bytes) else (e.stderr or ""))
        if r.kind == "proton":
            ws = os.path.join(r.c["proton"], "files", "bin", "wineserver")
            if os.path.exists(ws): subprocess.run([ws, "-k"], env=dict(os.environ, WINEPREFIX=os.path.dirname(r.drive_c)))
    # Second run: the frontend alone, temporarily marked as a console program. .NET 1.1 then prints
    # the unhandled exception (type, message, stack) to stderr, which is what we actually need.
    shell = os.path.join(root, "Underground", "GVR", "GvrRoot", "UniverShell2.exe")
    L2 = ["== frontend .NET exception (console run) =="]
    if os.path.exists(shell):
        raw = bytearray(open(shell, "rb").read()); bak = shell + ".diagbak"
        pe = struct.unpack_from("<I", raw, 0x3c)[0]; so = pe + 24 + 68
        if struct.unpack_from("<H", raw, so)[0] == 2:
            shutil.copy2(shell, bak); raw[so:so + 2] = struct.pack("<H", 3); open(shell, "wb").write(raw)
            try:
                env2 = r.env({"WINEDLLOVERRIDES": CLR_OVERRIDES, "WINEDEBUG": "-all", "DXVK_LOG_LEVEL": "none"})
                out = ""
                try:
                    p2 = subprocess.run(r.cmd([ROOT_WIN + "\\Underground\\GVR\\GvrRoot\\UniverShell2.exe"]), env=env2,
                                        cwd=os.path.dirname(shell), capture_output=True, text=True, errors="replace", timeout=45)
                    out = (p2.stdout or "") + (p2.stderr or "")
                except subprocess.TimeoutExpired as e:
                    out = "(still running after 45 s - it did NOT crash this way)\n" + "".join(
                        (x.decode("latin1") if isinstance(x, bytes) else (x or "")) for x in (e.stdout, e.stderr))
                    if r.kind == "proton":
                        ws = os.path.join(r.c["proton"], "files", "bin", "wineserver")
                        if os.path.exists(ws): subprocess.run([ws, "-k"], env=dict(os.environ, WINEPREFIX=os.path.dirname(r.drive_c)))
                L2 += [l for l in out.splitlines() if l.strip() and "capsule-capture" not in l and "ntsync" not in l][-200:]
            finally:
                shutil.copy2(bak, shell); os.remove(bak)
        else: L2.append("(UniverShell2.exe subsystem is not GUI - skipped)")
    open(ini, "w", encoding="latin1", newline="").write(ini_txt)          # logging back off
    keep = []
    for l in trace.splitlines():
        if "looking for" in l or "map_image" in l or "InitDLL" in l: continue
        if re.search(r"reg:", l) and not re.search(r"gvr|globalvr|nfsu|underground|NETFramework", l, re.I): continue
        if re.search(r"exception|^\s+at |loaddll|warn:file|seh:|err:|reg:|not found|failed", l, re.I): keep.append(l)
    L += keep[-1500:]
    if os.path.isdir(logdir):
        for f in sorted(os.listdir(logdir)):
            if f.lower().endswith(".log"):
                L.append("== LOG/%s (last 400 lines) ==" % f)
                L += open(os.path.join(logdir, f), encoding="latin1", errors="replace").read().splitlines()[-400:]
    L += L2
    open(out_path, "w").write("\n".join(L) + "\n")
    log("diagnostic report written to " + out_path)

GAC_PROBE = ("System.Windows.Forms", "1.0.5000.0__b77a5c561934e089", "System.Windows.Forms.dll")
def _gac_ok(r):
    return os.path.exists(os.path.join(r.drive_c, "windows", "assembly", "GAC", *GAC_PROBE))
def _wow64(r): return os.path.isdir(os.path.join(r.drive_c, "windows", "syswow64"))

def clr_registry(r):
    body = ('"InstallRoot"="C:\\\\windows\\\\Microsoft.NET\\\\Framework\\\\"\n"OnlyUseLatestCLR"=dword:00000000\n"DbgJITDebugLaunchSetting"=dword:00000001\n',
            '"4322"="3706-4322"\n', '"Install"=dword:00000001\n"SP"=dword:00000001\n')
    t = "REGEDIT4\n"
    for base in (["SOFTWARE"] + (["SOFTWARE\\Wow6432Node"] if _wow64(r) else [])):
        t += "\n[HKEY_LOCAL_MACHINE\\%s\\Microsoft\\.NETFramework]\n%s" % (base, body[0])
        t += "\n[HKEY_LOCAL_MACHINE\\%s\\Microsoft\\.NETFramework\\policy\\v1.1]\n%s" % (base, body[1])
        t += "\n[HKEY_LOCAL_MACHINE\\%s\\Microsoft\\NET Framework Setup\\NDP\\v1.1.4322]\n%s" % (base, body[2])
    r.regedit(t)

GVR_REGISTRY = [  # from src/GvrInputEmu/NfsuPrivReg.cpp (the values GVRInputRaw.dll serves on Windows)
    ('Gvr\\hercules\\Boot', 'BootValue', 'dword:00000002'),
    ('Gvr\\hercules\\Dongle', 'Inserted', 'dword:00000000'),
    ('Gvr\\hercules\\GVRBoot', None, None),
    ('Gvr\\hercules\\GVRCacheWarmer', 'NumResources', 'dword:00000000'),
    ('Gvr\\hercules\\GVRCoinMonitor', 'CoinMeterMask1', 'dword:00000000'),
    ('Gvr\\hercules\\GVRCoinMonitor', 'CoinMeterMask2', 'dword:00000004'),
    ('Gvr\\hercules\\GVRCrashMonitor', 'NumApps', 'dword:00000005'),
    ('Gvr\\hercules\\GVRCrashMonitor', 'SleepDelay', 'dword:00000064'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog00', 'cmdargs', ''),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog00', 'delay', 'dword:0000ea60'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog00', 'enabled', 'dword:00000003'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog00', 'path', '%GVRROOT%'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog00', 'program', 'GVRDongleMonitor.exe'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog01', 'cmdargs', ' '),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog01', 'delay', 'dword:0000ea60'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog01', 'enabled', 'dword:00000001'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog01', 'path', '%GVRROOT%'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog01', 'program', 'GVRCoinMonitor.exe'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog02', 'cmdargs', ''),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog02', 'delay', 'dword:00000064'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog02', 'enabled', 'dword:00000001'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog02', 'path', '%GVRROOT%'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog02', 'program', 'GVRStallMonitor.exe'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog03', 'cmdargs', ''),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog03', 'delay', 'dword:00000064'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog03', 'enabled', 'dword:00000000'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog03', 'path', '%GVRROOT%'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog03', 'program', 'GVRCacheWarmer.exe'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog04', 'cmdargs', '-nosnapshot'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog04', 'delay', 'dword:0000ea60'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog04', 'enabled', 'dword:00000001'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog04', 'path', '%GVRROOT%'),
    ('Gvr\\hercules\\GVRCrashMonitor\\Prog04', 'program', 'Univershell2.exe'),
    ('Gvr\\hercules\\GVRDongleMonitor', None, None),
    ('Gvr\\hercules\\GVRStallMonitor', None, None),
    ('Gvr\\hercules\\UNDERGROUNDGVR', None, None),
    ('Gvr\\hercules\\UniverShell2', 'Restart_Flags', '0'),
    ('Gvr\\hercules\\UniverShell2', 'Restart_Idle', '300000'),
    ('Gvr\\hercules\\UniverShell2', 'Restart_Reset', '82800000'),
    ('Gvr\\hercules\\UniverShell2', 'Restart_Timeout', '86400000'),
    ('Gvr\\hercules\\UniverShell2', 'RestartEnable', '1'),
    ('Gvr\\Installer\\DeskTopEngine', 'Exists', 'dword:00000001'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'GvrEventLogRemovalThreshold', '30'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'LeaderboardWaitTime', '20000'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'MaxObjectLoadCount', '30'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PatchDownloadPath', '%ROOT%\\PatchService\\'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PatchMaxDownloadRetry', '9'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PatchMaxExecutionRetry', '1'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PlayerCardRequestThreshold', '20'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PlusSchemaPath', '%GVRPLUS%\\1\\schema\\nfscabinetXml.enc'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'PublicKeyPath', '%GVRPLUS%\\1\\key\\publickey.xml'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'SyncRetryInterval', '15'),
    ('Gvr\\Plus\\1.1\\Cabinet', 'WebServerIP', '66.107.15.47'),
    ('Gvr\\Plus\\1.1\\Server', 'PlusSchemaPath', '%GVRPLUS%\\1\\schema\\nfsserverXml.enc'),
    ('GlobalVR', 'PQI Version', 'PGA 2.0.0'),
    ('GlobalVR\\Need For Speed UnderGround', 'Build', '027'),
    ('GlobalVR\\Need For Speed UnderGround', 'Prefix', ''),
    ('GlobalVR\\Need For Speed UnderGround', 'Suffix', ''),
    ('GlobalVR\\Need For Speed UnderGround', 'Version', '1.1.0'),
    ('GVRShell\\Operator\\Games\\NFSUNDERGROUND', 'Ini', '%UG%\\NFSUnderground.ini'),
]

def gvr_registry(r, root_win):
    """Under Wine GVRInputRaw.dll cannot hook RegOpenKeyA ("private registry OFF"), so the shell would
    find no HKLM\SOFTWARE\Gvr / GlobalVR / GVRShell keys and die with a .NET exception. Write them for real."""
    ug = root_win + "\\Underground"
    subst = {"%UG%": ug, "%GVRROOT%": ug + "\\GVR\\GvrRoot", "%GVRPLUS%": ug + "\\GVR\\GvrPlus", "%ROOT%": root_win}
    def val(v):
        if v.startswith("dword:"): return v
        for a, b in subst.items(): v = v.replace(a, b)
        return '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"')
    t = "REGEDIT4\n"
    for base in ["SOFTWARE"] + (["SOFTWARE\\Wow6432Node"] if _wow64(r) else []):
        last = None
        for k, n, v in GVR_REGISTRY:
            if k != last: t += "\n[HKEY_LOCAL_MACHINE\\%s\\%s]\n" % (base, k); last = k
            if n is not None: t += '"%s"=%s\n' % (n, val(v))
    r.regedit(t)
    log("arcade registry keys written (Gvr, GlobalVR, GVRShell)")

APP_LOCAL_ASM = re.compile(r"^(System(\..+)?|Microsoft\.(VisualBasic|VisualC|JScript|Vsa)(\..+)?|Accessibility|CustomMarshalers|cscompmgd)\.dll$", re.I)
def finish_clr(r):
    """After the files are real: registry + GAC (via the real MSI, or app-local copies as a fallback)."""
    clr_registry(r); log(".NET 1.1 registry entries written")
    if _gac_ok(r): log(".NET 1.1 global assembly cache present"); return True
    log("registering .NET 1.1 with its own installer (now that its loader is real) - a few minutes")
    dep = os.path.join(PKG, "Dependencies", "DotNet11")
    w = os.path.join(r.drive_c, "nfsu_gvr_setup", "msi"); adm = os.path.join(r.drive_c, "nfsu_gvr_setup", "msi_admin")
    shutil.rmtree(os.path.join(r.drive_c, "nfsu_gvr_setup"), ignore_errors=True); os.makedirs(w)
    shutil.copy2(os.path.join(dep, "dotnetfx.exe"), w); shutil.copy2(os.path.join(dep, "NDP1.1sp1-KB867460-X86.exe"), w)
    W, A = r.to_win(w), r.to_win(adm)
    logdir = os.path.join(r.drive_c, "Games", "NFSU_GVR", "runtime"); os.makedirs(logdir, exist_ok=True)
    ov = {"WINEDLLOVERRIDES": "regsvcs.exe=b;" + CLR_OVERRIDES}
    r.run([W + "\\dotnetfx.exe", "/q", "/c", "/t:" + W])
    r.run([W + "\\NDP1.1sp1-KB867460-X86.exe", "/Xp:" + W + "\\netfxsp.msp"])
    r.run(["msiexec", "/a", W + "\\netfx.msi", "TARGETDIR=" + A, "/qn"])
    msi = A + "\\netfx.msi" if os.path.exists(os.path.join(adm, "netfx.msi")) else W + "\\netfx.msi"
    if os.path.exists(os.path.join(adm, "netfx.msi")) and os.path.exists(os.path.join(w, "netfxsp.msp")):
        r.run(["msiexec", "/a", msi, "/p", W + "\\netfxsp.msp", "/qn"])
    r.run(["msiexec", "/i", msi, "/qn", "/norestart", "/l*v", r.to_win(os.path.join(logdir, "netfx_install.log"))], extra=ov)
    shutil.rmtree(os.path.join(r.drive_c, "nfsu_gvr_setup"), ignore_errors=True)
    ensure_native_mscoree(r)          # in case the MSI swapped anything back
    clr_registry(r)
    if _gac_ok(r): log(".NET 1.1 is fully registered (GAC present)"); return True
    # fallback: strong-named assemblies are also found next to the program that uses them
    fw = os.path.join(r.drive_c, "windows", "Microsoft.NET", "Framework", "v1.1.4322")
    root = os.path.join(r.drive_c, "Games", "NFSU_GVR", "Underground")
    dirs = [root, os.path.join(root, "GVR", "GvrRoot"), os.path.join(root, "GVR", "GvrPlus", "1", "lib")]
    n = 0
    for f in os.listdir(fw):
        if APP_LOCAL_ASM.match(f) and "thunk" not in f.lower():
            for d in dirs:
                if os.path.isdir(d) and not find_ci(d, f): shutil.copy2(os.path.join(fw, f), os.path.join(d, f)); n += 1
    warn("the .NET 1.1 installer did not register its assemblies (see runtime/netfx_install.log); "
         "placed %d framework assemblies next to the game instead" % n)
    return True

# Pass these on every launch too: Proton re-applies its own overrides, the environment wins.
CLR_OVERRIDES = "mscoree=n;mscorwks=n;fusion=n"

def install_dotnet(r):
    if dotnet_present(r): log(".NET 1.1 already present in the prefix"); return True
    dep = os.path.join(PKG, "Dependencies", "DotNet11")
    dfx, sp1 = os.path.join(dep, "dotnetfx.exe"), os.path.join(dep, "NDP1.1sp1-KB867460-X86.exe")
    if not (os.path.exists(dfx) and os.path.exists(sp1)): die("Dependencies/DotNet11 (dotnetfx.exe + SP1) missing from the package")
    # wine-mono answers for mscoree and would shadow the real CLR - remove it first
    lst = r.run(["uninstaller", "--list"], capture=True)
    for line in (lst.stdout or "").splitlines():
        m = re.match(r"(\{[0-9A-Fa-f-]+\})\|\|\|.*Mono", line)
        if m: log("removing Wine Mono (it replaces mscoree.dll)"); r.run(["uninstaller", "--remove", m.group(1)])
    # a 32-bit plain-Wine prefix can use winetricks' own (well-trodden) recipe first
    if r.kind == "wine" and r.c.get("win32") and shutil.which("winetricks"):
        log("trying winetricks dotnet11sp1 (32-bit prefix)")
        subprocess.run(["winetricks", "-q", "dotnet11sp1"], env=r.env())
        if dotnet_present(r): log(".NET 1.1 installed via winetricks"); return True
    w = os.path.join(r.drive_c, "nfsu_gvr_setup", "dotnet11"); adm = w + "_admin"
    os.makedirs(w, exist_ok=True)
    shutil.copy2(dfx, w); shutil.copy2(sp1, w)
    W = r.to_win(w); A = r.to_win(adm)
    ov = {"WINEDLLOVERRIDES": "regsvcs.exe=b;mscoree=n,b;mscorwks=n;fusion=n"}
    log("extracting .NET 1.1 + SP1")
    r.run([W + "\\dotnetfx.exe", "/q", "/c", "/t:" + W], extra=ov)
    r.run([W + "\\NDP1.1sp1-KB867460-X86.exe", "/Xp:" + W + "\\netfxsp.msp"], extra=ov)
    if not os.path.exists(os.path.join(w, "netfx.msi")): warn("dotnetfx.exe did not extract netfx.msi"); return False
    have_sp = os.path.exists(os.path.join(w, "netfxsp.msp"))
    # 1) the exact method that works on Windows 10/11 x64: SP1 slipstreamed into an admin image
    if have_sp:
        log("installing .NET 1.1 SP1 (slipstreamed admin image - same as the Windows installer)")
        r.run(["msiexec", "/a", W + "\\netfx.msi", "TARGETDIR=" + A, "/qn"], extra=ov)
        if os.path.exists(os.path.join(adm, "netfx.msi")):
            r.run(["msiexec", "/a", A + "\\netfx.msi", "/p", W + "\\netfxsp.msp", "/qn"], extra=ov)
            r.run(["msiexec", "/i", A + "\\netfx.msi", "/qn", "/norestart"], extra=ov)
    # 2) fallback: plain MSI install, then apply SP1 as a patch
    if not dotnet_present(r):
        log("slipstream route did not finish - trying plain install + SP1 patch")
        r.run(["msiexec", "/i", W + "\\netfx.msi", "/qn", "/norestart"], extra=ov)
        if have_sp and dotnet_present(r):
            r.run(["msiexec", "/p", W + "\\netfxsp.msp", "REINSTALL=ALL", "REINSTALLMODE=omus", "/qn", "/norestart"], extra=ov)
    ok = dotnet_present(r)
    if ok:
        r.regedit("REGEDIT4\n\n[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]\n"
                  "\"mscoree\"=\"native,builtin\"\n\"mscorwks\"=\"native\"\n\"fusion\"=\"native\"\n")
        log(".NET 1.1 installed in the prefix")
    else:
        warn(".NET 1.1 could not be installed in this prefix. See Linux/README.md -> 'If .NET 1.1 will not install'.")
    src = _find_mscoree(adm) or _find_mscoree(w)
    if src:
        os.makedirs(os.path.dirname(mscoree_cache(r)), exist_ok=True); shutil.copy2(src, mscoree_cache(r))
    shutil.rmtree(os.path.join(r.drive_c, "nfsu_gvr_setup", "dotnet11"), ignore_errors=True)
    shutil.rmtree(adm, ignore_errors=True)
    return ok

# =============================================================================== install
def cmd_install(a):
    conf = load_conf(a); r = Runner(conf); save_conf(conf)
    log("runner : %s   prefix: %s" % (conf["runner"], conf["prefix"]))
    if not os.path.isdir(r.drive_c):
        log("creating the prefix (first run of %s can take a while)" % conf["runner"])
        r.run(["wineboot", "-u"])
        if not os.path.isdir(r.drive_c): die("prefix was not created at " + r.drive_c)
    root = os.path.join(r.drive_c, "Games", "NFSU_GVR")
    ug = os.path.join(root, "Underground"); gvrroot = os.path.join(ug, "GVR", "GvrRoot")
    gvrplus = os.path.join(ug, "GVR", "GvrPlus"); gvr = os.path.join(ug, "GVR", "Gvr")
    ugW = win_join(ROOT_WIN, "Underground"); grW = win_join(ugW, "GVR", "GvrRoot")
    gpW = win_join(ugW, "GVR", "GvrPlus"); gvW = win_join(ugW, "GVR", "Gvr")
    installed = os.path.exists(os.path.join(ug, "UndergroundGVR.exe")) and os.path.exists(os.path.join(gvrroot, "UniverShell2.exe"))

    if installed and not a.force:
        log("game files already present - repairing the rest (use --force to re-extract)")
    else:
        if not (a.disc1 and a.disc2): die("--disc1 and --disc2 are required (ISO files or extracted folders)")
        work = os.path.join(r.drive_c, "nfsu_gvr_setup"); cab = os.path.join(work, "cab"); ext = os.path.join(work, "Extracted")
        shutil.rmtree(ext, ignore_errors=True)
        log("staging Disc 1"); stage_disc(os.path.expanduser(a.disc1), ["data1.hdr", "data1.cab", "data2.cab"], cab)
        log("staging Disc 2"); stage_disc(os.path.expanduser(a.disc2), ["data3.cab"], cab)
        for c in ("data2.cab", "data3.cab"):
            if os.path.getsize(os.path.join(cab, c)) < 100 << 20: die(c + " is too small - incomplete disc image")
        log("unpacking the InstallShield cabinets")
        n = Cab(cab).extract_all(ext); log("  %d files" % n)
        g = os.path.join(ext, "GvrRoot", "gvr")
        if not os.path.exists(os.path.join(g, "SHELLCARS.gvr")): die("shell content missing after extraction (Disc 2 data3.cab unreadable?)")
        log("building the game tree in " + ROOT_WIN)
        copy_contents(os.path.join(ext, "GvrGame"), ug)
        copy_contents(os.path.join(ext, "GvrRoot"), gvrroot)
        for n_ in ("gvr_data", "system"): copy_contents(os.path.join(ext, "GVR", n_), os.path.join(gvr, n_))
        gp1 = os.path.join(gvrplus, "1")
        copy_contents(os.path.join(ext, "Plus"), gp1)
        copy_contents(os.path.join(ext, "PlusScripts"), os.path.join(gp1, "scripts"))
        for d in ("SharedDlls", "[Support]Non-SelfRegistering", "[Engine]SelfRegistering"): copy_contents(os.path.join(ext, d), os.path.join(gp1, "lib"))
        os.makedirs(os.path.join(gp1, "schema"), exist_ok=True)
        for f in ("nfscabinet.enc", "nfscabinetXml.enc", "nfscabinet_Content.enc"):
            s = find_ci(os.path.join(ext, "Plus"), f)
            if s: shutil.copy2(s, os.path.join(gp1, "schema", f))
        copy_contents(os.path.join(ext, "Fonts"), os.path.join(root, "Fonts"))   # reference copy, like Windows
        shutil.rmtree(work, ignore_errors=True)

    log("app-local runtime DLLs"); copy_contents(os.path.join(PKG, "DLLs"), ug); copy_contents(os.path.join(PKG, "DLLs"), gvrroot)
    log("SQLite backend (no SQL Server)")
    sq = os.path.join(PKG, "SQLite")
    for d in (ug, gvrroot):
        for f in ("PLUSDE.dll", "sqlite3.dll", "GvrSqlite.dll"): shutil.copy2(os.path.join(sq, f), os.path.join(d, f))
    os.makedirs(os.path.join(gvrplus, "1", "lib"), exist_ok=True); shutil.copy2(os.path.join(sq, "PLUSDE.dll"), os.path.join(gvrplus, "1", "lib", "PLUSDE.dll"))
    db = os.path.join(gvrplus, "game.db")
    if os.path.exists(db) and not a.force: log("  keeping existing game.db")
    else: shutil.copy2(os.path.join(sq, "game.db"), db)

    log("repointing arcade paths")
    subs_bat = [(r"C:\GvrRoot", grW), (r"C:\GvrPlus", gpW), (r"C:\Underground", ugW), ("C:\\Gvr\\", gvW + "\\")]
    for top in (ug, gvrroot, gvrplus, gvr):
        for dp, _, fs in os.walk(top):
            for f in fs:
                if not f.lower().endswith(".bat"): continue
                p = os.path.join(dp, f); s = open(p, encoding="latin1", newline="").read(); o = s
                for x, y in subs_bat: s = re.sub(re.escape(x), lambda m, y=y: y, s, flags=re.I)
                if s != o: open(p, "w", encoding="latin1", newline="").write(s); log("  rewrote " + f)
    subs = [(r"^c:\\gvrplus", gpW), (r"^c:\\gvrroot", grW), (r"^c:\\gvr(?=\\|$)", gvW), (r"^c:\\underground", ugW)]
    for name in ("CommandlineArgs_data.gvr", "OperatorData.gvr", "normalData.gvr", "OpReg_data.gvr"):
        p = find_ci(os.path.join(gvrroot, "gvr"), name)
        if p: patch_gvrd(p, subs, [ugW, grW, gpW, gvW])
        else: warn(name + " missing")
    for d in (ug, gvrroot, os.path.join(gvrplus, "1", "bin")):
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.lower().endswith(".exe.config"): os.remove(os.path.join(d, f))

    gs = find_ci(os.path.join(gvr, "system"), "GammaSet.exe") if os.path.isdir(os.path.join(gvr, "system")) else None
    if gs: os.replace(gs, gs + ".arcade-disabled"); log("cabinet GammaSet.exe disabled (it calls NVIDIA's NvCpl)")

    log("card emulator (career mode)")
    for f in ("GVRSCR28.dll", "PCSCSCR2.dll", "GvrCardKey.exe"):
        if not os.path.exists(os.path.join(PKG, "CardEmu", f)):
            warn("CardEmu/%s is missing from the package - career mode may stay greyed out" % f); continue
        for d in (ug, gvrroot):
            dst = os.path.join(d, f)
            if os.path.exists(dst) and f != "GvrCardKey.exe" and not os.path.exists(dst + ".real-hardware"): shutil.copy2(dst, dst + ".real-hardware")
            shutil.copy2(os.path.join(PKG, "CardEmu", f), dst)

    log("fonts (Wine loads everything in C:\\windows\\Fonts)")
    os.makedirs(os.path.join(root, "Fonts"), exist_ok=True)
    for f in os.listdir(os.path.join(PKG, "Fonts")):
        shutil.copy2(os.path.join(PKG, "Fonts", f), os.path.join(root, "Fonts", f))
        shutil.copy2(os.path.join(PKG, "Fonts", f), os.path.join(r.drive_c, "windows", "Fonts", f))

    for f in ("GvrLaunch.exe", "NFSU_GVR.ico"): shutil.copy2(os.path.join(PKG, f), os.path.join(root, f))
    ini = os.path.join(root, "gvr_settings.ini")
    fresh = not os.path.exists(ini)
    if fresh: shutil.copy2(os.path.join(PKG, "gvr_settings.ini"), ini)

    # 60 fps cap: the physics is frame-rate tied. Proton/umu already run d3d9 through DXVK, so a
    # dxvk.conf is enough; with plain Wine we drop the bundled DXVK d3d9.dll next to the game.
    open(os.path.join(ug, "dxvk.conf"), "w").write("# cap NFSU to 60fps (physics is framerate-tied)\nd3d9.maxFrameRate = 60\n")
    reg = "REGEDIT4\n"
    for exe in ("UndergroundGVR.exe", "UniverShell2.exe"):
        reg += "\n[HKEY_CURRENT_USER\\Software\\Wine\\AppDefaults\\%s\\DllOverrides]\n" % exe
        for dll in ("dsound", "msvcr71", "msvcp71", "atl"): reg += "\"%s\"=\"native,builtin\"\n" % dll
    if conf["runner"] == "wine":
        shutil.copy2(os.path.join(PKG, "Dependencies", "DXVK", "d3d9.dll"), os.path.join(ug, "d3d9.dll"))
        reg += "\n[HKEY_CURRENT_USER\\Software\\Wine\\AppDefaults\\UndergroundGVR.exe\\DllOverrides]\n\"d3d9\"=\"native,builtin\"\n"
    if a.shell_wined3d:
        reg += "\n[HKEY_CURRENT_USER\\Software\\Wine\\AppDefaults\\UniverShell2.exe\\DllOverrides]\n\"d3d9\"=\"builtin\"\n"
    r.regedit(reg)

    gvr_registry(r, ROOT_WIN)
    ok = True
    if not a.skip_dotnet:
        install_dotnet(r)                         # the normal installer (often only half works under Proton)
        ok = ensure_native_mscoree(r)             # real files in place of Wine's stand-ins
        if ok and dotnet_present(r): ok = finish_clr(r)   # registry + assembly cache
        ok = ok and dotnet_present(r)
    if ok and dotnet_present(r):
        regasm = r"C:\windows\Microsoft.NET\Framework\v1.1.4322\RegAsm.exe"
        for n_ in ("GvrPeUtil.dll", "GvrPeSchemaUtil.dll", "GvrPeClient.dll", "GvrPeEngine.dll", "GvrPeDialer.dll"):
            p = find_ci(os.path.join(gvrplus, "1", "lib"), n_)
            if p: r.run([regasm, r.to_win(p), "/codebase"], capture=True)
        log("GvrPlus assemblies registered (best effort)")

    if not a.no_widescreen:
        widescreen(os.path.join(ug, "UndergroundGVR.exe"))
        w, h = (a.width, a.height) if a.width and a.height else (native_resolution() or (1920, 1080))
    else:
        nat = native_resolution() or (1440, 1080); w = min(nat[0], nat[1] * 4 // 3) // 2 * 2; h = w * 3 // 4 // 2 * 2
        if a.width and a.height: w, h = a.width, a.height
    if fresh or a.width: set_ini_resolution(ini, w, h); log("gvr_settings.ini [Display] -> %dx%d" % (w, h))

    script = write_launcher(conf, root)
    log("DONE.  Play:  python3 %s run   (or %s)" % (os.path.abspath(__file__), script))
    if not a.skip_dotnet and not dotnet_present(r): warn(".NET 1.1 is NOT installed - the frontend will not start until it is. See Linux/README.md.")

def write_launcher(conf, root):
    p = os.path.join(root, "play-nfsu-gvr.sh")
    open(p, "w").write("#!/bin/bash\n# NFS Underground GVR - starts the game through Proton (used by the Steam shortcut)\n"
                       "export PYTHONDONTWRITEBYTECODE=1\nexec python3 '%s' run --prefix '%s' \"$@\"\n" % (os.path.abspath(__file__), conf["prefix"]))
    os.chmod(p, 0o755); return p

def cmd_run(a):
    conf = load_conf(a); r = Runner(conf)
    root = os.path.join(r.drive_c, "Games", "NFSU_GVR")
    if not os.path.exists(os.path.join(root, "GvrLaunch.exe")): die("not installed in " + conf["prefix"] + " - run 'install' first")
    extra = {"DXVK_FRAME_RATE": "60", "WINEDLLOVERRIDES": CLR_OVERRIDES}
    if getattr(a, "trace", False): extra["WINEDEBUG"] = "+loaddll,+reg,warn+file,+seh,err+all,fixme-all"
    env = r.env(extra)
    # Started by Steam (shortcut), the process inherits Steam's own environment: the overlay in
    # LD_PRELOAD, the Steam runtime's LD_LIBRARY_PATH and Steam's STEAM_COMPAT_* / PRESSURE_VESSEL_*
    # settings. With those the frontend crashes at "Waiting for all components to initialize"; from a
    # terminal (clean environment) it runs. So start Proton with the terminal-like environment.
    keep = {"STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH"}
    dropped = []
    for k in list(env):
        if k in ("LD_PRELOAD", "LD_LIBRARY_PATH", "SteamOverlayGameId", "STEAM_RUNTIME", "STEAM_RUNTIME_LIBRARY_PATH") or \
           (k.startswith(("STEAM_COMPAT_", "PRESSURE_VESSEL_", "SDL_GAMECONTROLLER_IGNORE")) and k not in keep):
            dropped.append(k); env.pop(k)
    try:
        os.makedirs(os.path.join(root, "LOG"), exist_ok=True)
        with open(os.path.join(root, "LOG", "launch-env.txt"), "w") as fo:
            fo.write("started by Steam: %s\nremoved: %s\n\n" % ("yes" if "SteamGameId" in os.environ or "SteamAppId" in os.environ else "no", ", ".join(dropped) or "-"))
            for k in sorted(os.environ): fo.write("%s=%s\n" % (k, os.environ[k]))
    except OSError: pass
    ini = os.path.join(root, "gvr_settings.ini"); ini_txt = None
    if getattr(a, "log", False):
        ini_txt = open(ini, encoding="latin1", newline="").read()
        open(ini, "w", encoding="latin1", newline="").write(re.sub(r"(?im)^(\s*Log\s*=\s*)\w+", r"\g<1>true", ini_txt))
    try:
        if getattr(a, "trace", False):
            out = os.path.join(root, "LOG"); os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, "wine-trace.txt"), "w") as fo:
                rc = subprocess.run(r.cmd([ROOT_WIN + "\\GvrLaunch.exe"]), env=env, cwd=root, stdout=fo, stderr=subprocess.STDOUT).returncode
        else:
            rc = subprocess.run(r.cmd([ROOT_WIN + "\\GvrLaunch.exe"]), env=env, cwd=root).returncode
    finally:
        if ini_txt is not None: open(ini, "w", encoding="latin1", newline="").write(ini_txt)
    sys.exit(rc)

def cmd_widescreen(a):
    conf = load_conf(a); r = Runner(conf)
    root = os.path.join(r.drive_c, "Games", "NFSU_GVR")
    widescreen(os.path.join(root, "Underground", "UndergroundGVR.exe"), revert=a.revert)
    ini = os.path.join(root, "gvr_settings.ini")
    if a.revert:
        nat = native_resolution() or (1440, 1080); w = min(nat[0], nat[1] * 4 // 3) // 2 * 2; h = w * 3 // 4 // 2 * 2
    else:
        w, h = (a.width, a.height) if a.width and a.height else (native_resolution() or (1920, 1080))
    set_ini_resolution(ini, w, h); log("gvr_settings.ini [Display] -> %dx%d" % (w, h))

def cmd_dotnet(a):
    conf = load_conf(a); install_dotnet(Runner(conf))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    def common(p):
        p.add_argument("--prefix", default="~/Games/nfsu-gvr", help="Wine/Proton prefix folder (default ~/Games/nfsu-gvr)")
        p.add_argument("--runner", choices=["umu", "proton", "wine"])
        p.add_argument("--proton", help="Proton folder (for --runner proton; optional PROTONPATH for umu)")
        p.add_argument("--win32", action="store_true", help="(wine runner) create a 32-bit prefix")
    p = sp.add_parser("install"); common(p)
    p.add_argument("--disc1", help="nfsug1_1-disc1.iso or a folder with its files")
    p.add_argument("--disc2", help="nfsug1_1-disc2.iso or a folder with its files")
    p.add_argument("--width", type=int); p.add_argument("--height", type=int)
    p.add_argument("--no-widescreen", action="store_true", help="keep the stock 4:3 projection")
    p.add_argument("--skip-dotnet", action="store_true")
    p.add_argument("--shell-wined3d", action="store_true", help="run the frontend on WineD3D instead of DXVK")
    p.add_argument("--force", action="store_true", help="re-extract the discs and reset game.db")
    p.set_defaults(fn=cmd_install)
    p = sp.add_parser("run"); common(p)
    p.add_argument("--log", action="store_true", help="turn on the game's [Debug] Log for this run")
    p.add_argument("--trace", action="store_true", help="run with Wine tracing (slow) -> LOG/wine-trace.txt")
    p.set_defaults(fn=cmd_run)
    p = sp.add_parser("widescreen"); common(p)
    p.add_argument("--revert", action="store_true"); p.add_argument("--width", type=int); p.add_argument("--height", type=int)
    p.set_defaults(fn=cmd_widescreen)
    p = sp.add_parser("dotnet"); common(p); p.set_defaults(fn=cmd_dotnet)
    a = ap.parse_args(); a.fn(a)

if __name__ == "__main__":
    main()
