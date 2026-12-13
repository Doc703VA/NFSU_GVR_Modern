<#
  One-run Windows 10/11 setup for NFS Underground GlobalVR (add-on to iGThomas's NFSU_GVR).

  1. finds the two disc images (in this folder or Downloads, recognised by their volume label);
     if they are missing, opens the archive.org page and waits for the user's downloads
  2. downloads iGThomas's NFSU_GVR_Portable release from GitHub (pinned, SHA-256 checked) -
     it carries the installer and the old runtimes (.NET 1.1 SP1, DirectX 9, VC++ 7.x, DXVK)
  3. extracts the ISOs to Disc1\ and Disc2\ (no mounting, no extra tools)
  4. adds the widescreen patch to the package and runs its normal installer
  5. offers the Hor+ widescreen patch, then removes the temporary disc folders

  Extra options are passed to the upstream installer, e.g.  Install-Windows.bat -InstallRoot D:\NFSU_GVR
#>
$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"          # Windows PowerShell's progress bar makes downloads crawl

$Here  = Split-Path -Parent $MyInvocation.MyCommand.Path      # ...\addon
$Top   = Split-Path -Parent $Here                              # the folder the user unpacked
$Pkg   = Join-Path $Top "NFSU_GVR_Portable"
$DlDir = Join-Path $Top "_download"

# ---- the upstream package this add-on was built and tested against -------------------------
$PkgTag  = "v2.2"
$PkgUrl  = "https://github.com/iGThomas/NFSU_GVR/releases/download/v2.2/NFSU_GVR_Portable-2.2.zip"
$PkgSha  = "231584a119c90e1a2b19af778018c7411da754f25ad9bb09cf55e0a85d6830cc"
$Disc1Id = "NFSUG1_1_027_1"
$Disc2Id = "NFSUG1_1_027_2"

function Say($m, $c = "Gray") { Write-Host $m -ForegroundColor $c }
function Step($m) { Write-Host ""; Write-Host "==> $m" -ForegroundColor Cyan }
function Fail($m) { throw $m }
$lnk = $null; $lnkOld = $null
trap {
    Write-Host ""; Write-Host ("FAILED: " + $_.Exception.Message) -ForegroundColor Red
    try { if ($lnkOld -and (Test-Path $lnkOld) -and -not (Test-Path $lnk)) { Move-Item $lnkOld $lnk -Force } } catch {}
    exit 1
}

function Sha256File($p) {
    $s = [System.Security.Cryptography.SHA256]::Create(); $fs = [System.IO.File]::OpenRead($p)
    try { -join ($s.ComputeHash($fs) | ForEach-Object { $_.ToString("x2") }) } finally { $fs.Close() }
}

Add-Type -Path (Join-Path $Here "IsoExtract.cs")

# ---- 1. disc images -------------------------------------------------------------------------
# Looked for in this folder and in the Downloads folder, by volume label (file names don't matter).
# If they are missing, the archive.org page is opened for the user to download them, and setup
# picks them up by itself as soon as both downloads have finished.
$DiscPage = "https://archive.org/details/nfsug_gvr"
function Get-DownloadsDir {
    try { $d = (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path; if ($d -and (Test-Path $d)) { return $d } } catch {}
    $d = Join-Path $env:USERPROFILE "Downloads"; if (Test-Path $d) { return $d }; return $null
}
function Test-Finished($p) {     # a browser still writing the file keeps it locked
    try { $s = [System.IO.File]::Open($p, 'Open', 'Read', 'None'); $s.Close(); return $true } catch { return $false }
}
$SearchDirs = @($Top); $dl = Get-DownloadsDir; if ($dl -and $dl -ne $Top) { $SearchDirs += $dl }
function Find-Discs {
    $r = @{ 1 = $null; 2 = $null }
    foreach ($dir in $SearchDirs) {
        foreach ($f in (Get-ChildItem -Path $dir -Filter *.iso -File -ErrorAction SilentlyContinue)) {
            if ($f.Length -lt 17 * 2048) { continue }
            $id = ""; try { $id = [NfsuIso]::VolumeId($f.FullName) } catch {}     # still being written
            $n = if ($id -eq $Disc1Id) { 1 } elseif ($id -eq $Disc2Id) { 2 } else { 0 }
            if ($n -and -not $r[$n] -and (Test-Finished $f.FullName)) { $r[$n] = $f.FullName }
        }
    }
    if (-not $r[1] -and (Test-Path (Join-Path $Top "Disc1\data1.hdr"))) { $r[1] = "folder" }
    if (-not $r[2] -and (Test-Path (Join-Path $Top "Disc2\data3.cab"))) { $r[2] = "folder" }
    return $r
}

Step ("Looking for the two disc images in: " + ($SearchDirs -join "  and  "))
$found = Find-Discs
if (-not ($found[1] -and $found[2])) {
    $need = @(); if (-not $found[1]) { $need += "nfsug1_1-disc1.iso" }; if (-not $found[2]) { $need += "nfsug1_1-disc2.iso" }
    Say ""
    Say "  The game discs are not here yet. Opening the archive.org page in your browser..." Yellow
    Say ("  Download: " + ($need -join "  and  ") + "   (you don't need nfsug-recovery.iso or the big zip)") Yellow
    Say "  Leave them in your Downloads folder - setup continues by itself when they have finished." Yellow
    Say "  (Press Q to stop waiting.)" DarkGray
    # through explorer.exe so the browser opens as the normal user, not elevated like this script
    try { Start-Process -FilePath "explorer.exe" -ArgumentList $DiscPage } catch { Say "  Could not open a browser - go to $DiscPage" Yellow }
    $t0 = Get-Date; $last = ""
    while ($true) {
        Start-Sleep -Seconds 5
        $found = Find-Discs
        if ($found[1] -and $found[2]) { break }
        $msg = "  waiting... Disc 1: " + $(if ($found[1]) { "found" } else { "not yet" }) + "   Disc 2: " + $(if ($found[2]) { "found" } else { "not yet" })
        if ($msg -ne $last) { Say $msg; $last = $msg }
        $quit = $false
        try { if ([Console]::KeyAvailable -and ([Console]::ReadKey($true).Key -eq 'Q')) { $quit = $true } } catch {}
        if ($quit) { Fail "Stopped. Run Install-Windows.bat again when both discs have downloaded." }
        if (((Get-Date) - $t0).TotalHours -gt 3) { Fail "Gave up waiting after 3 hours. Run Install-Windows.bat again when both discs have downloaded." }
    }
}
$iso1 = if ($found[1] -ne "folder") { $found[1] } else { $null }
$iso2 = if ($found[2] -ne "folder") { $found[2] } else { $null }
Say ("  Disc 1: " + $(if ($iso1) { $iso1 } else { "Disc1 folder" }))
Say ("  Disc 2: " + $(if ($iso2) { $iso2 } else { "Disc2 folder" }))

# ---- 2. upstream package ----------------------------------------------------------------------
Step "Getting the NFSU GVR Portable package ($PkgTag, by iGThomas)"
if (Test-Path (Join-Path $Pkg "Install-NFSU-GVR-Portable.ps1")) {
    Say "  already downloaded"
} else {
    New-Item -ItemType Directory -Force -Path $DlDir | Out-Null
    $zip = Join-Path $DlDir "NFSU_GVR_Portable-2.2.zip"
    if (-not ((Test-Path $zip) -and ((Sha256File $zip) -eq $PkgSha))) {
        Say "  downloading $PkgUrl (about 150 MB)"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $curl = Join-Path $env:WINDIR "System32\curl.exe"
        if (Test-Path $curl) {
            & $curl -L --fail --retry 3 -o $zip $PkgUrl
            if ($LASTEXITCODE -ne 0) { Fail "download failed (curl exit $LASTEXITCODE) - check your internet connection and try again" }
        } else {
            Invoke-WebRequest -Uri $PkgUrl -OutFile $zip -UseBasicParsing
        }
    }
    $h = Sha256File $zip
    if ($h -ne $PkgSha) { Remove-Item $zip -Force; Fail "the downloaded package does not match the tested release (SHA-256 $h). Run the setup again." }
    Say "  checksum OK - unpacking"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $tmp = Join-Path $DlDir "unpack"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $tmp)
    $inner = Join-Path $tmp "NFSU_GVR_Portable"
    if (-not (Test-Path $inner)) { $inner = $tmp }
    if (Test-Path $Pkg) { Remove-Item $Pkg -Recurse -Force }
    Move-Item $inner $Pkg
    Remove-Item $DlDir -Recurse -Force
}

# ---- 3. add-on files into the package ----------------------------------------------------------
Step "Adding the widescreen patch to the package"
Copy-Item (Join-Path $Here "Widescreen") (Join-Path $Pkg "Widescreen") -Recurse -Force
# the verifier must accept the widescreen-patched UndergroundGVR.exe as a good file
$ver = Join-Path $Pkg "Verify-NFSU-GVR.ps1"
$old = 'if ($h -ne $sha) { [void]$hashBad.Add("$tag$rel"); continue }'
$new = '$wsOk = ($rel -eq "underground\undergroundgvr.exe" -and $h -eq "ebda78dae5fa8100f3c9da37f424144eb22c66057bde8198dbb326485034ac9a")  # widescreen patch' +
       "`r`n        " + 'if ($h -ne $sha -and -not $wsOk) { [void]$hashBad.Add("$tag$rel"); continue }'
$txt = [System.IO.File]::ReadAllText($ver)
if ($txt.Contains($old)) { [System.IO.File]::WriteAllText($ver, $txt.Replace($old, $new)); Say "  verifier updated" }
elseif ($txt.Contains('$wsOk')) { Say "  verifier already updated" }
else { Say "  (verifier layout changed - left as is; it may report UndergroundGVR.exe as modified after widescreen)" Yellow }

# ---- 4. extract the discs --------------------------------------------------------------------
$d1 = Join-Path $Top "Disc1"; $d2 = Join-Path $Top "Disc2"; $made = @()
if ($iso1 -and -not (Test-Path (Join-Path $d1 "data1.hdr"))) {
    Step "Extracting Disc 1 (no mounting needed)"; Say ("  " + [NfsuIso]::Extract($iso1, $d1) + " files"); $made += $d1 }
if ($iso2 -and -not (Test-Path (Join-Path $d2 "data3.cab"))) {
    Step "Extracting Disc 2"; Say ("  " + [NfsuIso]::Extract($iso2, $d2) + " files"); $made += $d2 }

# ---- 5. the upstream installer -----------------------------------------------------------------
Step "Running the NFSU GVR installer (it asks where to install the game)"
$lnk = Join-Path ([Environment]::GetFolderPath("DesktopDirectory")) "NFS Underground GVR.lnk"
# The installer always (re)writes this shortcut as its very last step, so a shortcut that appears
# means the install finished. An existing one (earlier install) is set aside and put back if not.
$lnkOld = Join-Path $env:TEMP "NFS Underground GVR.lnk.before-setup"
if (Test-Path $lnkOld) { Remove-Item $lnkOld -Force }
$noLnk = $args -contains "-NoShortcut"
if (-not $noLnk -and (Test-Path $lnk)) { Move-Item $lnk $lnkOld -Force }
$argv = @("-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Pkg "Install-NFSU-GVR-Portable.ps1"),
          "-Disc1Path", $d1, "-Disc2Path", $d2) + $args
$p = Start-Process -FilePath "powershell.exe" -ArgumentList ($argv | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -Wait -PassThru -NoNewWindow
$installed = ($p.ExitCode -eq 0) -and ($noLnk -or (Test-Path $lnk))
if (Test-Path $lnkOld) {
    if (Test-Path $lnk) { Remove-Item $lnkOld -Force }       # replaced by the new one
    else { Move-Item $lnkOld $lnk -Force }                    # not installed: put the old shortcut back
}
if ($p.ExitCode -ne 0) { Fail "the installer reported a problem (see the messages above)." }
if (-not $installed) {
    Say "  The installer was cancelled or did not finish - nothing more to do." Yellow
    exit 0
}

# ---- 6. widescreen -----------------------------------------------------------------------------
Write-Host ""
$ans = Read-Host "Apply the widescreen (Hor+) patch and use your screen's native resolution? [Y/n]"
if ($ans -notmatch '^[nN]') {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Pkg "Widescreen\Apply-Widescreen.ps1") -NoPause
}

# ---- 7. tidy up --------------------------------------------------------------------------------
if ($made.Count) {
    Step "Removing the temporary disc folders this setup made (your .iso files are kept)"
    foreach ($d in $made) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
}
Step "All done. Start the game with the 'NFS Underground GVR' shortcut on your desktop."
Say "  Settings (resolution, controller): gvr_settings.ini in the install folder."
exit 0
