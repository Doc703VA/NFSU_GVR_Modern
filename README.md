# NFS Underground GlobalVR – Windows 11 & SteamOS add-on (one-run install + widescreen)

A one-click installer for the **Global VR arcade version of Need for Speed Underground** on
Windows 11 PCs and SteamOS handhelds (tested on Windows 11 and a ROG Ally X).

**This is an add-on to [NFSU_GVR by iGThomas](https://github.com/iGThomas/NFSU_GVR).**
All of the hard work of making the arcade game run outside its cabinet is his. This add-on
does not contain his package. The installer downloads his official release
([v2.2](https://github.com/iGThomas/NFSU_GVR/releases/tag/v2.2)) straight from his GitHub
and checks its SHA-256, so you always get his unmodified files. His package also carries
the old runtimes the game needs (.NET 1.1 SP1, DirectX 9, Visual C++ 7.x, DXVK).

What the add-on adds:

* **No mounting** – the disc images are read directly, nothing is mounted.
* **One run** – downloads the package, extracts the discs, installs every runtime and the game.
* **SteamOS / Proton support** – installs into a Proton prefix and adds a Steam shortcut
  that works in Game Mode.
* **Hor+ widescreen patch** – real 16:9 / 16:10 / 21:9 field of view for the race instead of a
  stretched or cropped 4:3 picture (the menus and HUD stay 2D and are scaled).

## What you need

1. **The two game discs** – `nfsug1_1-disc1.iso` and `nfsug1_1-disc2.iso` from
   [archive.org/details/nfsug_gvr](https://archive.org/details/nfsug_gvr)
   (the same source the original project points to). You don't need `nfsug-recovery.iso`
   or the big zip.
2. An internet connection during setup (about 150 MB is downloaded from GitHub).
3. **Windows 10/11 64-bit**, or **SteamOS** (Steam Deck / ROG Ally) with
   **Proton Experimental** installed in Steam (Library › Tools).

The installer looks for the discs **in this folder and in your Downloads folder**, and
recognises each one by its volume label, so the file names don't matter.

## Windows 10 / 11

1. Double-click **`Install-Windows.bat`** and click **Yes** when Windows asks for admin rights.
2. The game's installer asks where to install the game (for example `C:\Games\NFSU_GVR`).
3. At the end, answer **Y** to the widescreen question to use your screen's native resolution.
4. Play with the **NFS Underground GVR** shortcut on your desktop.

You can delete this folder afterwards. Keep the two `.iso` files if you may want to install again.

## SteamOS (Steam Deck, ROG Ally) – Desktop Mode

1. Put this folder somewhere permanent, e.g. `~/Games/NFSU_GVR_Modern`.
   **Keep this folder afterwards** – the Steam shortcut starts the game through it.
2. Double-click **`Install on SteamOS.desktop`**, or open a terminal in this folder and run:
   ```
   bash Install-SteamOS.sh
   ```
   The install takes 10–20 minutes (mostly .NET 1.1). Steam restarts at the end.
3. Switch back to Game Mode: **NFS Underground GVR** is in your Library under *Non-Steam*.

Options: `--width 1280 --height 800` (Steam Deck panel; the default is 1920x1080),
`--no-widescreen`, `--proton GE-Proton`, `--no-shortcut`.

Troubleshooting:

| Problem | Fix |
|---|---|
| Steam's Properties › Target ends in `GvrLaunch.exe`, or the game crashes from Steam | `bash Install-SteamOS.sh --shortcut-only` |
| Want logs for a bug report | `bash Install-SteamOS.sh --test-log` or `--diagnose` (writes `diagnose-log.txt`) |

## Known issues

* **Black screen during the attract video.** The arcade's attract-mode video needs a video
  codec that isn't included, so that part of the loop shows a black screen. This is expected
  and harmless: press **A** on the controller (or **S** on the keyboard) to go to the menu.

## Settings

Resolution, fullscreen/window and the full controller map are in **`gvr_settings.ini`** in
the install folder. On SteamOS that is
`~/.local/share/Steam/steamapps/compatdata/3935768467/pfx/drive_c/Games/NFSU_GVR/`.

## What is in this folder

| | |
|---|---|
| `Install-Windows.bat` | Windows setup (runs `addon\Setup-Windows.ps1`) |
| `Install-SteamOS.sh`, `Install on SteamOS.desktop` | SteamOS / Linux setup (runs `addon/SteamOS/steamos_setup.py`) |
| `addon/IsoExtract.cs` | small ISO-9660/Joliet reader used on Windows (no mounting, no tools) |
| `addon/Widescreen/` | the Hor+ patch (`Apply-Widescreen.bat -Revert` undoes it) |
| `addon/Linux/` | Linux/Proton installer and launcher (`README.md` there for manual use) |

Created during setup: `NFSU_GVR_Portable/` (iGThomas's downloaded package). On Windows,
temporary `Disc1`/`Disc2` folders are also made and removed again when setup finishes.

## Credits

* **[iGThomas](https://github.com/iGThomas)** – [NFSU_GVR](https://github.com/iGThomas/NFSU_GVR),
  the portable install this add-on is built on: reverse engineering, the SQLite database
  provider, the launcher, input and card emulation, and the Windows installer.
  Community: [NFSU_GVR Discord](https://discord.gg/h7tBkSMbeB).
* Credited by the original project: **Ratface** ([Emuline.org](https://emuline.org)), for the
  default MSDE password discovery; **[SheepyChris](https://github.com/SheepyChris)**, for the PCMover idea.
* **[DXVK](https://github.com/doitsujin/dxvk)** (zlib license) – Direct3D 9 → Vulkan, used for the 60 fps cap.
* **[Proton](https://github.com/ValveSoftware/Proton)** / **[Wine](https://www.winehq.org)** – used on SteamOS, not included.
* **[SQLite](https://sqlite.org)** (public domain) – in the original package.
* Add-on: the SteamOS/Proton installer, the no-mount disc extraction and the widescreen patch.

## Disclaimer

Unofficial fan project. It is not affiliated with or endorsed by Electronic Arts, Global VR,
or the original NFSU_GVR author. *Need for Speed* and *Need for Speed Underground* are
trademarks of Electronic Arts Inc. No game files are included: you supply the disc images
yourself. The installer downloads the original package from its author's GitHub page and
does not redistribute it.
