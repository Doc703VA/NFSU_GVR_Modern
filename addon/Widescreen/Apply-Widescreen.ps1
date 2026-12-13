<#
  Apply-Widescreen.ps1  -  Hor+ widescreen for NFS Underground GlobalVR (UndergroundGVR.exe)

  What it does
  ------------
  The race engine builds its projection in FUN_005ce500 (camera FOV = ushort at camera+0xC4).
  Stock behaviour: horizontal FOV fixed, vertical FOV = horizontal * (render height / width),
  so 16:9 crops the top and bottom ("Vert-") and the picture looks zoomed / stretched.

  This patch makes the player views (and their reflections) Hor+:
    * vertical FOV is always the original 4:3 value, whatever the resolution;
    * horizontal FOV widens with the screen: tan(h'/2) = tan(h/2) * (W/H) / (4/3);
    * the per-view focal length (used for LOD / sprite sizing) is corrected the same way;
    * the rear-view mirror view is left untouched.
  At any 4:3 resolution the result is bit-for-bit the stock projection.

  It is 7 small byte patches (two jumps into unused padding inside the EXE). Every byte is
  checked before anything is written, a backup (UndergroundGVR.exe.4x3-original) is kept,
  and -Revert puts the original back.

  Usage (normally via Apply-Widescreen.bat):
     Apply-Widescreen.ps1                         # find the install, patch, set native resolution
     Apply-Widescreen.ps1 -InstallRoot D:\NFSU_GVR
     Apply-Widescreen.ps1 -Width 2560 -Height 1440
     Apply-Widescreen.ps1 -KeepResolution         # patch only, leave gvr_settings.ini alone
     Apply-Widescreen.ps1 -Revert                 # restore the stock 4:3 exe + largest 4:3 size

  Known limits: the HUD and the frontend menus (UniverShell2) are 2D and are simply stretched
  to the screen; only the 3D race view is corrected.
#>
[CmdletBinding()]
param(
    [string]$InstallRoot = "",
    [int]$Width = 0,
    [int]$Height = 0,
    [switch]$KeepResolution,
    [switch]$Revert,
    [switch]$NoPause
)
$ErrorActionPreference = "Stop"

$ShaOrig    = "023a61ef74e86dcd5613016810af6da0fbcf6e4e6104943796b098e3bd468be1"
$ShaPatched = "ebda78dae5fa8100f3c9da37f424144eb22c66057bde8198dbb326485034ac9a"
$Patches = @(
    @{ n='.text VirtualSize (maps the padding used by the 2nd cave)'; o=0x248; old='D04F2F00'; new='00502F00' }
    @{ n='vertical FOV: ignore render-target aspect'; o=0x1CE5DF; old='D84C241C'; new='90909090' }
    @{ n='vertical FOV: 4:3 baseline constant'; o=0x3B871C; old='2EBA683F'; new='C9269B3F' }
    @{ n='hook: horizontal projection scale'; o=0x1CE693; old='8B4C2428D9E0'; new='E9B0EF090090' }
    @{ n='hook: focal length'; o=0x1CE6CF; old='D95F0C33FF'; new='E9FC781200' }
    @{ n='cave: horizontal projection scale'; o=0x26D648; old=('CC'*53); new='D9E08B47044883F804772183F802741CDB056C867B00DB0568867B00D80DA4557000DEF9D84C2428D95C24288B4C2428E91C10F6FF' }
    @{ n='cave: focal length'; o=0x2F5FD0; old=('00'*46); new='8B47044883F804771B83F8027416DB056C867B00DB0568867B00D80DA4557000DEF9DEC9D95F0C33FFE9D686EDFF' }
)

function Say($m,$c="Gray"){ Write-Host $m -ForegroundColor $c }
function Done($code){ if(-not $NoPause){ Write-Host ""; Read-Host "Press Enter to close" | Out-Null }; exit $code }
trap { Say ("FAILED: " + $_.Exception.Message) Red; Done 1 }

function HexToBytes([string]$h){ $b = New-Object byte[] ($h.Length/2); for($i=0;$i -lt $b.Length;$i++){ $b[$i]=[Convert]::ToByte($h.Substring($i*2,2),16) }; return ,$b }
function BytesEq([byte[]]$a,[int]$off,[byte[]]$b){ for($i=0;$i -lt $b.Length;$i++){ if($a[$off+$i] -ne $b[$i]){ return $false } }; return $true }
function Sha256File($p){ $s=[System.Security.Cryptography.SHA256]::Create(); $fs=[System.IO.File]::OpenRead($p); try { -join ($s.ComputeHash($fs) | ForEach-Object { $_.ToString("x2") }) } finally { $fs.Close() } }

function Find-Install {
    if($InstallRoot){ return $InstallRoot.TrimEnd('\') }
    # 1. the desktop shortcut the installer made
    try {
        $lnk = Join-Path ([Environment]::GetFolderPath("DesktopDirectory")) "NFS Underground GVR.lnk"
        if(Test-Path $lnk){
            $t = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk).TargetPath
            $d = Split-Path -Parent $t
            foreach($c in @($d, (Split-Path -Parent $d), (Split-Path -Parent (Split-Path -Parent $d)))){
                if($c -and (Test-Path (Join-Path $c "Underground\UndergroundGVR.exe"))){ return $c }
            }
        }
    } catch {}
    # 2. common places
    foreach($c in @("C:\Games\NFSU_GVR","C:\Games\NFSUGA\NFSU_GVR","D:\Games\NFSU_GVR","D:\NFSU_GVR","C:\NFSU_GVR")){
        if(Test-Path (Join-Path $c "Underground\UndergroundGVR.exe")){ return $c }
    }
    # 3. ask
    Add-Type -AssemblyName System.Windows.Forms
    $f = New-Object System.Windows.Forms.FolderBrowserDialog
    $f.Description = "Select the NFS Underground GVR install folder (the one that holds GvrLaunch.exe and the Underground folder)"
    if($f.ShowDialog() -eq "OK"){ return $f.SelectedPath.TrimEnd('\') }
    throw "No install folder selected."
}

function Get-NativeMode {
    try {
        Add-Type -ErrorAction Stop @"
using System;using System.Runtime.InteropServices;
public class GvrWsMode{
 [DllImport("user32.dll",CharSet=CharSet.Ansi)] static extern bool EnumDisplaySettingsA(string d,int n,ref DEVMODE m);
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Ansi)] public struct DEVMODE{
  [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string dmDeviceName;
  public ushort dmSpecVersion,dmDriverVersion,dmSize,dmDriverExtra; public uint dmFields;
  public short u1,u2,u3,u4,u5,u6,u7,u8; public short dmColor,dmDuplex,dmYResolution,dmTTOption,dmCollate;
  [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string dmFormName;
  public ushort dmLogPixels; public uint dmBitsPerPel,dmPelsWidth,dmPelsHeight,dmDisplayFlags,dmDisplayFrequency;}
 public static uint[] Current(){ var m=new DEVMODE(); m.dmSize=(ushort)Marshal.SizeOf(typeof(DEVMODE));
  if(!EnumDisplaySettingsA(null,-1,ref m)) return new uint[]{0,0};
  return new uint[]{m.dmPelsWidth,m.dmPelsHeight}; } }
"@
        $c=[GvrWsMode]::Current(); if($c[0] -ge 640 -and $c[1] -ge 480){ return @([int]$c[0],[int]$c[1]) }
    } catch {}
    return $null
}

function Set-IniResolution($iniPath,$w,$h){
    $section=""; $out=@()
    foreach($line in (Get-Content $iniPath)){
        $t=$line.Trim()
        if($t -match '^\[(.+)\]$'){ $section=$matches[1] }
        elseif($section -eq "Display" -or $section -eq "Race" -or $section -eq "Shell"){
            if($t -match '^Width\s*='){  $out += "Width=$w";  continue }
            if($t -match '^Height\s*='){ $out += "Height=$h"; continue }
        }
        $out += $line
    }
    Set-Content -Path $iniPath -Value $out -Encoding ASCII
}

# ------------------------------------------------------------------------------------------
$root = Find-Install
$exe  = Join-Path $root "Underground\UndergroundGVR.exe"
$bak  = "$exe.4x3-original"
$ini  = Join-Path $root "gvr_settings.ini"
if(!(Test-Path $exe)){ throw "UndergroundGVR.exe not found under $root\Underground - run the installer first." }
Say "Install : $root"
if(Get-Process -Name UndergroundGVR,UniverShell2 -ErrorAction SilentlyContinue){ throw "The game is running - close it first." }

$sha = Sha256File $exe
if($Revert){
    if($sha -eq $ShaOrig){ Say "UndergroundGVR.exe is already the stock 4:3 build." Green }
    else {
        $b=[System.IO.File]::ReadAllBytes($exe)
        foreach($p in $Patches){ if(!(BytesEq $b $p.o (HexToBytes $p.new))){ throw "Cannot revert: '$($p.n)' is not the widescreen patch. Restore $bak by hand or reinstall." } }
        foreach($p in $Patches){ $o=HexToBytes $p.old; [Array]::Copy($o,0,$b,$p.o,$o.Length) }
        [System.IO.File]::WriteAllBytes($exe,$b)
        Say "Widescreen patch removed - stock projection restored." Green
    }
    if(Test-Path $ini){
        $m = Get-NativeMode
        if($m){ $w=[Math]::Min($m[0],[Math]::Floor($m[1]*4/3)); $w=[int]($w-($w%2)); $h=[int]([Math]::Floor($w*3/4)); $h=$h-($h%2)
            Set-IniResolution $ini $w $h; Say "gvr_settings.ini -> ${w}x${h} (largest 4:3 on this screen)" }
    }
    Done 0
}

if($sha -eq $ShaPatched){
    Say "UndergroundGVR.exe already has the widescreen patch." Green
} else {
    if($sha -ne $ShaOrig){ Say "Note: UndergroundGVR.exe is not the stock build ($sha). Checking the patch sites byte by byte..." Yellow }
    $b=[System.IO.File]::ReadAllBytes($exe)
    foreach($p in $Patches){ if(!(BytesEq $b $p.o (HexToBytes $p.old))){ throw ("Unexpected bytes at '{0}' (offset 0x{1:X}). This exe is a different build - nothing was changed." -f $p.n,$p.o) } }
    if(!(Test-Path $bak)){ Copy-Item -LiteralPath $exe $bak; Say "Backup  : $bak" }
    foreach($p in $Patches){ $n=HexToBytes $p.new; [Array]::Copy($n,0,$b,$p.o,$n.Length); Say ("  patched {0}" -f $p.n) }
    [System.IO.File]::WriteAllBytes($exe,$b)
    $after = Sha256File $exe
    if($sha -eq $ShaOrig -and $after -ne $ShaPatched){ throw "Post-patch checksum mismatch - restore $bak." }
    Say "Widescreen (Hor+) patch applied." Green
}

if(-not $KeepResolution -and (Test-Path $ini)){
    if($Width -le 0 -or $Height -le 0){
        $m = Get-NativeMode
        if($m){ $Width=$m[0]; $Height=$m[1] }
    }
    if($Width -gt 0 -and $Height -gt 0){
        Set-IniResolution $ini $Width $Height
        Say "gvr_settings.ini [Display] -> ${Width}x${Height}" Green
    } else { Say "Could not read the screen size - edit Width/Height in $ini yourself." Yellow }
}
Say ""
Say "Start the game with the desktop shortcut / GvrLaunch.exe as usual."
Say "Menus and HUD are 2D and stay stretched; the 3D race view is now correct widescreen."
Done 0
