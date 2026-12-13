<#
  One-run Windows 10/11 setup for NFS Underground GlobalVR (Modern add-on).

  1. finds the two disc images (any *.iso in the folder above, recognised by their volume label)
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
trap { Write-Host ""; Write-Host ("FAILED: " + $_.Exception.Message) -ForegroundColor Red; exit 1 }

function Sha256File($p) {
    $s = [System.Security.Cryptography.SHA256]::Create(); $fs = [System.IO.File]::OpenRead($p)
    try { -join ($s.ComputeHash($fs) | ForEach-Object { $_.ToString("x2") }) } finally { $fs.Close() }
}

Add-Type -Path (Join-Path $Here "IsoExtract.cs")

# ---- 1. disc images -------------------------------------------------------------------------
Step "Looking for the two disc images in $Top"
$iso1 = $null; $iso2 = $null
foreach ($f in Get-ChildItem -Path $Top -Filter *.iso -File) {
    $id = [NfsuIso]::VolumeId($f.FullName)
    if ($id -eq $Disc1Id) { $iso1 = $f.FullName; Say "  Disc 1: $($f.Name)" }
    elseif ($id -eq $Disc2Id) { $iso2 = $f.FullName; Say "  Disc 2: $($f.Name)" }
    else { Say "  (ignoring $($f.Name) - volume label '$id' is not an NFSU GVR disc)" DarkGray }
}
$have1 = $iso1 -or (Test-Path (Join-Path $Top "Disc1\data1.hdr"))
$have2 = $iso2 -or (Test-Path (Join-Path $Top "Disc2\data3.cab"))
if (-not ($have1 -and $have2)) {
    Fail ("Both disc images are needed. Download Disc 1 and Disc 2 from archive.org (see README.md) " +
          "and put the two .iso files in:`r`n    $Top")
}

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
$before = if (Test-Path $lnk) { (Get-Item $lnk).LastWriteTimeUtc } else { $null }
$argv = @("-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Pkg "Install-NFSU-GVR-Portable.ps1"),
          "-Disc1Path", $d1, "-Disc2Path", $d2) + $args
$p = Start-Process -FilePath "powershell.exe" -ArgumentList ($argv | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -Wait -PassThru -NoNewWindow
if ($p.ExitCode -ne 0) { Fail "the installer reported a problem (see the messages above)." }
$installed = (Test-Path $lnk) -and ((-not $before) -or ((Get-Item $lnk).LastWriteTimeUtc -ne $before))
if (-not $installed -and -not ($args -contains "-NoShortcut")) {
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
