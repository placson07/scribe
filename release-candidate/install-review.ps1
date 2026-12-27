# REVIEW-ONLY INSTALL SCRIPT — DO NOT EXECUTE WITHOUT EXPLICIT USER APPROVAL
# Requires: Approved Chrome/Edge unpacked extension ID + explicit confirmation.
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[a-p]{32}$')]
    [string]$ExtensionId,
    [switch]$WhatIfOnly
)
$ErrorActionPreference = 'Stop'

$Root = 'C:\Users\Administrator\Workspace\nova-cross-app-dev'
$RcDir = Join-Path $Root 'release-candidate'
$HostExe = Join-Path $Root 'bridge\native-host\target\release\nova-native-host.exe'
$InstallRoot = Join-Path $env:LOCALAPPDATA 'NovaCrossAppBridge'

if (-not (Test-Path $HostExe)) { throw "Missing native host binary: $HostExe" }

Write-Host "Planned install root: $InstallRoot"
Write-Host "Planned extension ID: $ExtensionId"
Write-Host "Planned HKCU keys:"
Write-Host "  HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge"
Write-Host "  HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge"

if ($WhatIfOnly) {
    Write-Host "WhatIfOnly specified — zero changes made."
    exit 0
}

$confirm = Read-Host "Type YES INSTALL to register native host manifests in HKCU"
if ($confirm -ne 'YES INSTALL') {
    Write-Host "Aborted — zero changes made."
    exit 1
}

New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
$chromeJson = Join-Path $InstallRoot 'com.nova.dictation.bridge.chrome.json'
$edgeJson = Join-Path $InstallRoot 'com.nova.dictation.bridge.edge.json'

(Get-Content (Join-Path $RcDir 'com.nova.dictation.bridge.chrome.json') -Raw).Replace('REPLACE_WITH_APPROVED_EXTENSION_ID', $ExtensionId) | Set-Content -Path $chromeJson -Encoding UTF8
(Get-Content (Join-Path $RcDir 'com.nova.dictation.bridge.edge.json') -Raw).Replace('REPLACE_WITH_APPROVED_EXTENSION_ID', $ExtensionId) | Set-Content -Path $edgeJson -Encoding UTF8

New-Item -Path 'HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge' -Name '(Default)' -Value $chromeJson

New-Item -Path 'HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge' -Name '(Default)' -Value $edgeJson

Write-Host "Registered HKCU native messaging manifests. Load $Root\extension manually in chrome://extensions or edge://extensions and grant origins individually."
