# REVIEW-ONLY ROLLBACK SCRIPT — DO NOT EXECUTE WITHOUT EXPLICIT USER APPROVAL
# Removes HKCU native messaging registrations and verifies Nova 1.9.1 rollback integrity.
$ErrorActionPreference = 'Stop'

$ExpectedNova191Hash = '4D8B072FBB0FD2618A183849F56A75B7EB80138DBECC892EF661B5F7E142F156'
$Nova191Exe = 'C:\Users\Administrator\Documents\Codex\2026-12-19\et-s-continue-my-nova-project\outputs\Nova-1.9.1.exe'
$InstallRoot = Join-Path $env:LOCALAPPDATA 'NovaCrossAppBridge'

$confirm = Read-Host "Type YES ROLLBACK to remove HKCU bridge registrations"
if ($confirm -ne 'YES ROLLBACK') {
    Write-Host "Aborted — zero changes made."
    exit 1
}

foreach ($key in @(
    'HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge',
    'HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge'
)) {
    if (Test-Path $key) {
        Remove-Item -Path $key -Recurse -Force
        Write-Host "Removed $key"
    }
}

if (Test-Path $InstallRoot) {
    $resolved = (Resolve-Path $InstallRoot).Path
    if ($resolved -like "*\NovaCrossAppBridge") {
        Remove-Item -Path $resolved -Recurse -Force
        Write-Host "Removed $resolved"
    }
}

$actual = (Get-FileHash $Nova191Exe -Algorithm SHA256).Hash
if ($actual -ne $ExpectedNova191Hash) {
    throw "ROLLBACK INTEGRITY MISMATCH: expected $ExpectedNova191Hash, got $actual"
}
Write-Host "Verified Nova 1.9.1 rollback integrity: $actual"
Write-Host "Also remove the unpacked extension manually from chrome://extensions or edge://extensions if loaded."
