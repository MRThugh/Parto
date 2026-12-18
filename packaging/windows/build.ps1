<#
.SYNOPSIS
    Build Parto for Windows 10/11 x64 using PyInstaller and Inno Setup 6.

.DESCRIPTION
    1. Reads and validates the authoritative version from parto/__init__.py.
    2. Generates a fresh multi-resolution Windows .ico from logo.png (into build/).
    3. Generates PyInstaller VSVersionInfo metadata for Parto.exe.
    4. Builds the standalone one-folder distribution (dist/Parto/).
    5. Validates dist/Parto/ structure, architecture, resources, and Qt plugins.
    6. Runs the non-interactive frozen smoke test (unless -SkipSmokeTest).
    7. Compiles Parto-Setup-{VERSION}-Windows-x64.exe via Inno Setup (ISCC.exe).
    8. Validates the compiled installer and writes a lowercase sha256sum-compatible checksum file.
#>

[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$OutputDir = "",
    [string]$ExpectedTag = "",
    [switch]$SkipChangelogCheck,
    [switch]$SkipSmokeTest,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $false)][string[]]$Arguments = @()
    )
    Write-Host ">>> $FilePath $($Arguments -join ' ')" -ForegroundColor Cyan
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $FilePath @Arguments
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevPref
    }
    if ($exitCode -ne 0) {
        throw "Command failed with exit code ${exitCode}: $FilePath"
    }
}

function Invoke-Capture {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $false)][string[]]$Arguments = @()
    )
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $raw = & $FilePath @Arguments
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevPref
    }
    return [PSCustomObject]@{
        Output   = ($raw | Out-String).Trim()
        ExitCode = $exitCode
    }
}

function Find-InnoSetupCompiler {
    $fromPath = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($null -ne $fromPath) {
        return $fromPath.Source
    }
    $candidates = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    if (Test-Path Env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return $candidate
        }
    }
    throw "Inno Setup 6 (ISCC.exe) was not found. Install it via 'winget install JRSoftware.InnoSetup' or 'choco install innosetup'."
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BuildDir = Join-Path $RepoRoot "build\windows"
$WorkDir = Join-Path $RepoRoot "build\pyinstaller"
$DistRoot = Join-Path $RepoRoot "dist"
$DistApp = Join-Path $DistRoot "Parto"
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $ReleaseDir = Join-Path $DistRoot "release"
} else {
    if ([System.IO.Path]::IsPathRooted($OutputDir)) {
        $ReleaseDir = $OutputDir
    } else {
        $ReleaseDir = Join-Path $RepoRoot $OutputDir
    }
}

Push-Location $RepoRoot
try {
    # Verify 64-bit Python interpreter
    $bitsResult = Invoke-Capture -FilePath $Python -Arguments @("-c", "import struct; print(struct.calcsize('P') * 8)")
    $bits = $bitsResult.Output
    if ($bitsResult.ExitCode -ne 0 -or $bits -ne "64") {
        throw "Windows packaging requires a 64-bit (x64) Python interpreter (detected: '$bits')."
    }

    # 1. Validate & capture authoritative version
    $verArgs = @("packaging/scripts/validate_version.py", "--repo-root", $RepoRoot, "--print")
    if (-not [string]::IsNullOrWhiteSpace($ExpectedTag)) {
        $verArgs += @("--tag", $ExpectedTag)
    }
    if ($SkipChangelogCheck) {
        $verArgs += "--skip-changelog"
    }
    $verResult = Invoke-Capture -FilePath $Python -Arguments $verArgs
    $AppVersion = $verResult.Output
    if ($verResult.ExitCode -ne 0 -or [string]::IsNullOrWhiteSpace($AppVersion)) {
        throw "Version validation failed."
    }
    Write-Host "Building Parto v$AppVersion for Windows x64" -ForegroundColor Green

    if ($Clean) {
        foreach ($dir in @($BuildDir, $WorkDir, $DistApp)) {
            if (Test-Path -LiteralPath $dir) {
                Remove-Item -LiteralPath $dir -Recurse -Force
            }
        }
    }

    New-Item -ItemType Directory -Force -Path $BuildDir, $ReleaseDir | Out-Null

    # 2. Generate multi-resolution Windows ICO from logo.png (without modifying logo.png)
    $IconPath = Join-Path $BuildDir "parto.ico"
    Invoke-Checked -FilePath $Python -Arguments @(
        "packaging/scripts/generate_icons.py",
        "--target", "windows",
        "--source", (Join-Path $RepoRoot "logo.png"),
        "--windows-out", $IconPath
    )

    # 3. Generate PyInstaller VSVersionInfo metadata for Parto.exe
    $VersionInfoPath = Join-Path $BuildDir "version_info.txt"
    Invoke-Checked -FilePath $Python -Arguments @(
        "packaging/scripts/generate_windows_version_info.py",
        "--repo-root", $RepoRoot,
        "--output", $VersionInfoPath
    )

    # 4. Run PyInstaller one-folder build
    $env:PARTO_WINDOWS_ICON = $IconPath
    $env:PARTO_WINDOWS_VERSION_FILE = $VersionInfoPath
    Invoke-Checked -FilePath $Python -Arguments @(
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", $DistRoot,
        "--workpath", $WorkDir,
        (Join-Path $RepoRoot "packaging\pyinstaller\parto.spec")
    )

    # 5. Validate PyInstaller one-folder bundle
    Invoke-Checked -FilePath $Python -Arguments @(
        "packaging/scripts/validate_package.py",
        "--mode", "dist",
        "--platform", "windows",
        "--path", $DistApp,
        "--expected-version", $AppVersion
    )

    # 6. Run non-interactive frozen smoke test
    if (-not $SkipSmokeTest) {
        Invoke-Checked -FilePath $Python -Arguments @(
            "packaging/scripts/run_smoke_test.py",
            "--executable", (Join-Path $DistApp "Parto.exe"),
            "--expected-version", $AppVersion,
            "--timeout", "60",
            "--report-out", (Join-Path $BuildDir "smoke_report_windows.json"),
            "--diagnostics-dir", (Join-Path $BuildDir "smoke_logs_windows")
        )
    }

    # 7. Compile Inno Setup installer
    $Iscc = Find-InnoSetupCompiler
    $IssScript = Join-Path $RepoRoot "packaging\windows\parto.iss"
    $LicenseFile = Join-Path $RepoRoot "LICENSE"
    Invoke-Checked -FilePath $Iscc -Arguments @(
        "/DAppVersion=$AppVersion",
        "/DSourceDir=$DistApp",
        "/DOutputDir=$ReleaseDir",
        "/DAppIcon=$IconPath",
        "/DLicenseFile=$LicenseFile",
        $IssScript
    )

    $InstallerName = "Parto-Setup-$AppVersion-Windows-x64.exe"
    $InstallerPath = Join-Path $ReleaseDir $InstallerName
    if (-not (Test-Path -LiteralPath $InstallerPath)) {
        throw "Expected installer was not produced: $InstallerPath"
    }

    # 8. Validate compiled installer
    Invoke-Checked -FilePath $Python -Arguments @(
        "packaging/scripts/validate_package.py",
        "--mode", "windows-installer",
        "--path", $InstallerPath,
        "--expected-version", $AppVersion
    )

    # Write sha256sum-compatible checksum (lowercase hex, two spaces, filename, LF newline)
    $Hash = (Get-FileHash -LiteralPath $InstallerPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $ChecksumPath = "$InstallerPath.sha256"
    [System.IO.File]::WriteAllText($ChecksumPath, "$Hash  $InstallerName`n", [System.Text.UTF8Encoding]::new($false))

    Write-Host "SUCCESS: Built $InstallerPath" -ForegroundColor Green
    Write-Host "SHA256:  $Hash" -ForegroundColor Green
}
finally {
    Pop-Location
}
