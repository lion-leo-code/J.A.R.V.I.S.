# builds jarvis.exe (and the installer if inno setup is installed).
# run from c:\jarvis in powershell:  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
# result: dist\jarvis\jarvis.exe  and, with inno setup, dist\installer\jarvis-setup-<version>.exe

param([string]$Iscc = "")  # optional: the full path to ISCC.exe if the script cannot find inno setup

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "no .venv found. run scripts\setup.ps1 first." }

Write-Host "1/4 installing the build tool (pyinstaller)"
& $py -m pip install --quiet pyinstaller

Write-Host "2/4 drawing the logo and icon"
& $py scripts\make_brand.py
if ($LASTEXITCODE -ne 0) { throw "icon step failed" }

Write-Host "3/4 building jarvis.exe (takes a few minutes)"
# a jarvis.exe still running from dist (for example in the tray) locks its files, so close that one first.
# only a copy running from this dist folder is closed; an installed jarvis elsewhere is left alone.
$distPath = Join-Path (Get-Location) "dist"
Get-Process jarvis -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($distPath, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object {
    Write-Host "closing the jarvis.exe that is running from dist"
    $_.Kill()
    $_.WaitForExit(5000) | Out-Null
}
if (Test-Path "dist\jarvis") {
    for ($try = 1; $try -le 5; $try++) {
        try { Remove-Item -Recurse -Force "dist\jarvis" -ErrorAction Stop; break }
        catch {
            if ($try -eq 5) { throw "could not clear dist\jarvis. quit jarvis from the tray icon (right click, quit jarvis), then run this again." }
            Start-Sleep -Seconds 2
        }
    }
}
& $py -m PyInstaller packaging\jarvis.spec --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }

Write-Host "checking the exe starts (jarvis.exe --selftest)"
$proc = Start-Process -FilePath "dist\jarvis\jarvis.exe" -ArgumentList "--selftest" -Wait -PassThru
if ($proc.ExitCode -ne 0) { throw "jarvis.exe --selftest failed with exit code $($proc.ExitCode)" }

$version = (& $py -c "import jarvis; print(jarvis.__version__)").Trim()
$size = [math]::Round(((Get-ChildItem dist\jarvis -Recurse | Measure-Object Length -Sum).Sum) / 1MB)
Write-Host "built dist\jarvis\jarvis.exe (version $version, $size mb on disk)"

Write-Host "4/4 installer"
function Find-Iscc {
    if ($Iscc -and (Test-Path $Iscc)) { return $Iscc }
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $roots = @("$env:LOCALAPPDATA\Programs", ${env:ProgramFiles(x86)}, $env:ProgramFiles) | Where-Object { $_ -and (Test-Path $_) }
    foreach ($root in $roots) {
        $folders = Get-ChildItem $root -Directory -Filter "Inno Setup*" -ErrorAction SilentlyContinue | Sort-Object Name -Descending
        foreach ($folder in $folders) {
            $candidate = Join-Path $folder.FullName "ISCC.exe"
            if (Test-Path $candidate) { return $candidate }
        }
    }
    $keys = @("HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*", "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
              "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*")
    foreach ($entry in (Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like "Inno Setup*" })) {
        if ($entry.InstallLocation) {
            $candidate = Join-Path $entry.InstallLocation "ISCC.exe"
            if (Test-Path $candidate) { return $candidate }
        }
    }
    return $null
}
$compiler = Find-Iscc  # (powershell names are not case sensitive, so this is kept apart from the -Iscc option)
if ($compiler) {
    Write-Host "using $compiler"
    & $compiler "/DAppVersion=$version" packaging\jarvis.iss
    if ($LASTEXITCODE -ne 0) { throw "inno setup failed" }
    Write-Host "installer: dist\installer\jarvis-setup-$version.exe"
} else {
    Write-Host "could not find ISCC.exe (the inno setup compiler), so no installer was made."
    Write-Host "if it is installed, find it with:  Get-ChildItem C:\ -Filter ISCC.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 3 FullName"
    Write-Host "then run:  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1 -Iscc ""C:\path\to\ISCC.exe"""
    Write-Host "if it is not installed: get it free from jrsoftware.org/isinfo.php, then run this script again."
}
