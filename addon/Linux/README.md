# NFS Underground GlobalVR on Linux (Proton / Wine) - advanced / manual use

> On SteamOS just run `Install-SteamOS.sh` in the top folder - it does all of this for you.
> This page is for other Linux setups. `Install-SteamOS.sh` copies this folder into the downloaded
> package as `NFSU_GVR_Portable/Linux/`; run the script from there (it finds the runtimes in that package).

`nfsu_gvr_linux.py` does everything `Install.bat` does on Windows, but natively on Linux:
it reads the ISOs directly (no mounting), unpacks the InstallShield cabinets itself, builds the
portable install inside a Proton/Wine prefix at `C:\Games\NFSU_GVR`, installs .NET 1.1 SP1 into
that prefix, and applies the widescreen patch. It only needs **Python 3** plus one of the runners below.
It was checked here against the project's `manifest.sha256`: every game file it lays down matches the reference Windows
install, except files that depend on the install path or change while you play.

## 1. Pick a runner

| Runner | What you need | Notes |
|---|---|---|
| `umu` (recommended) | [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) (`umu-run`) | Runs Proton outside Steam. It downloads GE-Proton by itself on first use. |
| `proton` | Any Proton folder, e.g. `~/.steam/steam/compatibilitytools.d/GE-Proton10-x` | Use `--proton <folder>`. |
| `wine` | System Wine (+ `winetricks` for the `--win32` route) | The fallback if .NET 1.1 will not go into a Proton prefix (see below). |

## 2. Install

```sh
cd /path/to/NFSU_GVR_Modern/NFSU_GVR_Portable/Linux
python3 nfsu_gvr_linux.py install \
    --disc1 "../../<disc 1>.iso" \
    --disc2 "../../<disc 2>.iso"
```

* `--disc1/--disc2` accept the `.iso` files **or** the extracted `Disc1`/`Disc2` folders.
* The prefix defaults to `~/Games/nfsu-gvr` (`--prefix` to change it). The game ends up in
  `~/Games/nfsu-gvr/drive_c/Games/NFSU_GVR` (`.../pfx/drive_c/...` with `--runner proton`).
* The resolution is set to your screen (read with `xrandr`). Steam Deck / no xrandr: add
  `--width 1280 --height 800`. `--no-widescreen` keeps the stock 4:3 picture.
* Re-running `install` without `--force` repairs an install and keeps your save data (`game.db`).

## 3. Play

```sh
python3 nfsu_gvr_linux.py run
# or the generated script:
~/Games/nfsu-gvr/drive_c/Games/NFSU_GVR/play-nfsu-gvr.sh
```

**From Steam (incl. Steam Deck Game Mode):** *Add a Non-Steam Game* → browse to
`.../drive_c/Games/NFSU_GVR/GvrLaunch.exe` → Properties → Compatibility → force a Proton
version (GE-Proton recommended) → Launch Options:

```
STEAM_COMPAT_DATA_PATH=$HOME/Games/nfsu-gvr DXVK_FRAME_RATE=60 %command%
```

That makes Steam reuse the prefix where .NET 1.1 was installed. (For `--runner proton`, use the same folder you passed as `--prefix`.)

`DXVK_FRAME_RATE=60` matters: the physics is tied to the frame rate (the cabinet ran at 60 Hz),
so uncapped driving runs too fast. `run` sets it for you and `install` also writes a `dxvk.conf`.

## 4. Widescreen

```sh
python3 nfsu_gvr_linux.py widescreen                 # apply + native resolution
python3 nfsu_gvr_linux.py widescreen --width 2560 --height 1080
python3 nfsu_gvr_linux.py widescreen --revert        # stock 4:3 again
```

These are the same byte patches as `Widescreen\Apply-Widescreen.ps1` on Windows (see that file's header).

## If .NET 1.1 will not install

The frontend (`UniverShell2.exe`) and the database engine (`PLUSDE.dll`, mixed-mode C++) need the
**real CLR 1.1**: Wine Mono and newer .NET versions crash it. That is the one hard dependency.
The script removes Wine Mono and tries, in order:

1. (32-bit Wine prefix only) `winetricks dotnet11sp1`;
2. the method that works on Windows 11 x64: SP1 slipstreamed into an MSI admin image, then installed;
3. a plain MSI install followed by the SP1 patch.

Proton prefixes are always 64-bit, and winetricks refuses .NET 1.1 there. If steps 2 and 3 also fail
(the log ends with `.NET 1.1 could not be installed`), use a 32-bit Wine prefix instead. That is
the route Wine has supported longest for .NET 1.1:

```sh
python3 nfsu_gvr_linux.py install --runner wine --win32 --prefix ~/Games/nfsu-gvr32 \
    --disc1 ../../nfsug1_1-disc1.iso --disc2 ../../nfsug1_1-disc2.iso
python3 nfsu_gvr_linux.py run --prefix ~/Games/nfsu-gvr32
```

(It needs a Wine build with 32-bit support. In Lutris/Bottles, point a 32-bit Wine runner at that prefix.)
After fixing .NET, run `install` again (no `--force`). It registers the GvrPlus assemblies.

## Troubleshooting

* Turn on logging: `[Debug] Log=true` in `gvr_settings.ini`, start once, read `NFSU_GVR/LOG/`.
* Menus missing or showing a white attract video: try `install --shell-wined3d`. It runs only the frontend
  on WineD3D. On Windows the frontend never uses DXVK, so this matches Windows.
* Controller: Proton/Steam Input exposes pads as XInput, which the game's input DLL reads directly.
