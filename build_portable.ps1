$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$appDir = Join-Path $root 'stage\app'
$distDir = Join-Path $root 'dist'
$stageOut = Join-Path $distDir 'Scribe-v2'
$zipOut = Join-Path $distDir 'Scribe-Portable-v2.zip'
$rtZipOut = Join-Path $distDir 'scribe-taglish-runtime-win64.zip'

# Refuse to overwrite a running executable
$running = Get-Process -Name 'scribe' -ErrorAction SilentlyContinue
if ($running) {
    throw "Close running scribe.exe before building (PIDs: $($running.Id -join ', '))."
}

Write-Output '=== Running Rust unit and integration tests ==='
Push-Location $appDir
cargo test -- --nocapture
if ($LASTEXITCODE -ne 0) { Pop-Location; throw 'cargo test failed' }

Write-Output '=== Building release scribe.exe ==='
cargo build --release
if ($LASTEXITCODE -ne 0) { Pop-Location; throw 'cargo build --release failed' }
Pop-Location

$exeSrc = Join-Path $appDir 'target\release\scribe.exe'
if (-not (Test-Path -LiteralPath $exeSrc)) { throw "Missing $exeSrc" }

Write-Output '=== Staging dist\Scribe-v2 ==='
if (Test-Path -LiteralPath $stageOut) { Remove-Item -LiteralPath $stageOut -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stageOut | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stageOut 'runtime\tinyasr') | Out-Null

Copy-Item -LiteralPath $exeSrc -Destination (Join-Path $stageOut 'scribe.exe') -Force
foreach ($f in @('tinyasr.dll', 'en-ru-uk.tzf.gz', 'silero_vad.onnx.gz')) {
    $src = Join-Path $root "stage\runtime\tinyasr\$f"
    if (-not (Test-Path -LiteralPath $src)) { throw "Missing $src" }
    Copy-Item -LiteralPath $src -Destination (Join-Path $stageOut "runtime\tinyasr\$f") -Force
}

$readmeTxt = @"
Scribe 2.0.0 (Pure Rust Portable)

1. Double-click scribe.exe to start Scribe. No Python, installer, or admin rights needed.
2. English dictation (TinyASR) works offline right out of the box.
3. To use Taglish dictation, open Settings -> Speech, select "Taglish · Whisper large v3 turbo", and click Save.
   Scribe will ask once before downloading the Taglish engine (~17 MB, GPU with CPU fallback) and Whisper turbo model (~845 MB).
4. Hold Shift+Z (or switch to Double tap Ctrl in Settings -> Shortcut) to dictate into any app.
5. Audio and transcripts stay on this PC.

Repo: https://github.com/placson07/scribe
"@
Set-Content -LiteralPath (Join-Path $stageOut 'README.txt') -Value $readmeTxt -Encoding UTF8

Write-Output '=== Packing dist\Scribe-Portable-v2.zip ==='
New-Item -ItemType Directory -Force -Path $distDir | Out-Null
if (Test-Path -LiteralPath $zipOut) { Remove-Item -LiteralPath $zipOut -Force }

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$fs = [System.IO.File]::Open($zipOut, [System.IO.FileMode]::Create)
$za = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
try {
    $minDate = New-Object System.DateTimeOffset(1980, 1, 1, 0, 0, 0, [System.TimeSpan]::Zero)
    $allFiles = Get-ChildItem -LiteralPath $stageOut -Recurse -File | Sort-Object FullName
    foreach ($file in $allFiles) {
        $rel = $file.FullName.Substring($stageOut.Length + 1).Replace('\', '/')
        $entry = $za.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Optimal)
        $mtime = New-Object System.DateTimeOffset($file.LastWriteTimeUtc, [System.TimeSpan]::Zero)
        if ($mtime -lt $minDate) { $mtime = $minDate }
        $entry.LastWriteTime = $mtime
        $es = $entry.Open()
        $in = [System.IO.File]::OpenRead($file.FullName)
        $in.CopyTo($es)
        $in.Close()
        $es.Close()
    }
} finally {
    $za.Dispose()
    $fs.Dispose()
}

# Build or verify Taglish runtime zip from native\ if present
$nativeDir = Join-Path $root 'native'
if (Test-Path -LiteralPath $nativeDir) {
    $dlls = Get-ChildItem -LiteralPath $nativeDir -Filter '*.dll' | Sort-Object Name
    if ($dlls.Count -gt 0 -and -not (Test-Path -LiteralPath $rtZipOut)) {
        $rfs = [System.IO.File]::Open($rtZipOut, [System.IO.FileMode]::Create)
        $rza = New-Object System.IO.Compression.ZipArchive($rfs, [System.IO.Compression.ZipArchiveMode]::Create)
        try {
            $minDate = New-Object System.DateTimeOffset(1980, 1, 1, 0, 0, 0, [System.TimeSpan]::Zero)
            foreach ($dll in $dlls) {
                $entry = $rza.CreateEntry($dll.Name, [System.IO.Compression.CompressionLevel]::Optimal)
                $mtime = New-Object System.DateTimeOffset($dll.LastWriteTimeUtc, [System.TimeSpan]::Zero)
                if ($mtime -lt $minDate) { $mtime = $minDate }
                $entry.LastWriteTime = $mtime
                $es = $entry.Open()
                $in = [System.IO.File]::OpenRead($dll.FullName)
                $in.CopyTo($es)
                $in.Close()
                $es.Close()
            }
        } finally {
            $rza.Dispose()
            $rfs.Dispose()
        }
    }
}

$stagedFiles = Get-ChildItem -LiteralPath $stageOut -Recurse -File
$unzippedBytes = ($stagedFiles | Measure-Object Length -Sum).Sum
$zipItem = Get-Item -LiteralPath $zipOut
$zipHash = (Get-FileHash -LiteralPath $zipOut -Algorithm SHA256).Hash.ToLowerInvariant()

Write-Output ''
Write-Output '=== Portable Build Summary ==='
Write-Output "Scribe-Portable-v2.zip : $([math]::Round($zipItem.Length / 1MB, 2)) MB ($($zipItem.Length) bytes), SHA-256: $zipHash"
Write-Output "Unzipped Scribe-v2     : $([math]::Round($unzippedBytes / 1MB, 2)) MB ($($stagedFiles.Count) files)"
$pyCheck = $stagedFiles | Where-Object { $_.Extension -eq '.py' -or $_.Name -eq 'python.exe' }
if ($pyCheck) { throw 'Unexpected Python file found in Scribe-v2!' }
Write-Output 'Python files in zip    : 0'
if (Test-Path -LiteralPath $rtZipOut) {
    $rtItem = Get-Item -LiteralPath $rtZipOut
    $rtHash = (Get-FileHash -LiteralPath $rtZipOut -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Output "Taglish runtime zip    : $([math]::Round($rtItem.Length / 1MB, 2)) MB ($($rtItem.Length) bytes), SHA-256: $rtHash"
}
$oldZip = Join-Path $distDir 'Scribe-Portable.zip'
if (Test-Path -LiteralPath $oldZip) {
    $oldBytes = (Get-Item -LiteralPath $oldZip).Length
    Write-Output "Comparison vs v1.0.0   : $([math]::Round($oldBytes / 1MB, 2)) MB (2,888 files) -> $([math]::Round($zipItem.Length / 1MB, 2)) MB ($($stagedFiles.Count) files)"
}
