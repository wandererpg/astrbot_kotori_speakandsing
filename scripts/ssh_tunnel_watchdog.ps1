$ErrorActionPreference = 'Stop'
$rootDir = Split-Path -Parent $PSScriptRoot
$cfgPath = Join-Path $rootDir 'tunnel_config.ini'

function Read-Ini($path) {
    $map = @{}
    if (Test-Path $path) {
        foreach ($line in Get-Content $path -Encoding UTF8) {
            $t = $line.Trim()
            if ($t -eq '' -or $t.StartsWith('#')) { continue }
            $idx = $t.IndexOf('=')
            if ($idx -gt 0) {
                $k = $t.Substring(0, $idx).Trim()
                $v = $t.Substring($idx + 1).Trim()
                $map[$k] = $v
            }
        }
    }
    return $map
}

function Save-IniValue($path, $key, $val) {
    $lines = Get-Content $path -Encoding UTF8
    $updated = $false
    $out = foreach ($line in $lines) {
        if ($line -match "^\s*$([regex]::Escape($key))\s*=") {
            $updated = $true
            "$key=$val"
        } else {
            $line
        }
    }
    if (-not $updated) { $out += "$key=$val" }
    Set-Content -Path $path -Value $out -Encoding UTF8
}

$cfg = Read-Ini $cfgPath
if ([string]::IsNullOrWhiteSpace($cfg['SERVER_HOST'])) {
    Write-Host '=== First-time SSH Reverse Tunnel Setup ===' -ForegroundColor Cyan
    $h = Read-Host 'Enter your cloud server IP or domain'
    $u = Read-Host "Enter SSH username [default: $($cfg['SERVER_USER'])]"
    if ([string]::IsNullOrWhiteSpace($u)) { $u = $cfg['SERVER_USER'] }
    $p = Read-Host "Enter SSH port [default: $($cfg['SERVER_PORT'])]"
    if ([string]::IsNullOrWhiteSpace($p)) { $p = $cfg['SERVER_PORT'] }
    $b = Read-Host "Remote bind address (172.17.0.1 for Docker bridge, 127.0.0.1 for host network) [default: $($cfg['REMOTE_BIND'])]"
    if ([string]::IsNullOrWhiteSpace($b)) { $b = $cfg['REMOTE_BIND'] }

    Save-IniValue $cfgPath 'SERVER_HOST' $h.Trim()
    Save-IniValue $cfgPath 'SERVER_USER' $u.Trim()
    Save-IniValue $cfgPath 'SERVER_PORT' $p.Trim()
    Save-IniValue $cfgPath 'REMOTE_BIND' $b.Trim()
    $cfg = Read-Ini $cfgPath
}

$serverHost = $cfg['SERVER_HOST']
$serverUser = if ($cfg['SERVER_USER']) { $cfg['SERVER_USER'] } else { 'root' }
$serverPort = if ($cfg['SERVER_PORT']) { $cfg['SERVER_PORT'] } else { '22' }
$remoteBind = if ($cfg['REMOTE_BIND']) { $cfg['REMOTE_BIND'] } else { '172.17.0.1' }
$ttsPort    = if ($cfg['TTS_PORT'])    { $cfg['TTS_PORT'] }    else { '9880' }
$rvcPort    = if ($cfg['RVC_PORT'])    { $cfg['RVC_PORT'] }    else { '7860' }
$sshKey     = $cfg['SSH_KEY']

if ([string]::IsNullOrWhiteSpace($sshKey)) {
    $defaultKey = Join-Path $env:USERPROFILE '.ssh\id_ed25519'
    if (Test-Path $defaultKey) { $sshKey = $defaultKey }
}

$sshArgs = @(
    '-N',
    '-p', $serverPort,
    '-o', 'ServerAliveInterval=20',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'TCPKeepAlive=yes',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-R', "${remoteBind}:${ttsPort}:127.0.0.1:${ttsPort}",
    '-R', "${remoteBind}:${rvcPort}:127.0.0.1:${rvcPort}"
)
if (-not [string]::IsNullOrWhiteSpace($sshKey) -and (Test-Path $sshKey)) {
    $sshArgs += @('-i', $sshKey, '-o', 'IdentitiesOnly=yes')
}
$sshArgs += "${serverUser}@${serverHost}"

Write-Host "============================================================" -ForegroundColor Green
Write-Host "  Kotori QQ Bot SSH Reverse Tunnel (Auto-Reconnect Watchdog)" -ForegroundColor Green
Write-Host "  Target: ${serverUser}@${serverHost}:${serverPort}"
if (-not [string]::IsNullOrWhiteSpace($sshKey)) {
    Write-Host "  SSHKey: ${sshKey}"
}
Write-Host "  TTS   : remote ${remoteBind}:${ttsPort} -> local 127.0.0.1:${ttsPort}"
Write-Host "  RVC   : remote ${remoteBind}:${rvcPort} -> local 127.0.0.1:${rvcPort}"
Write-Host "  AstrBot TTS base_url: http://${remoteBind}:${ttsPort}" -ForegroundColor Yellow
Write-Host "  AstrBot RVC base_url: http://${remoteBind}:${rvcPort}/" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Green

while ($true) {
    $ts = Get-Date -Format 'HH:mm:ss'
    Write-Host "[$ts] Connecting SSH reverse tunnel..." -ForegroundColor Cyan
    & ssh @sshArgs
    $code = $LASTEXITCODE
    $ts2 = Get-Date -Format 'HH:mm:ss'
    Write-Host "[$ts2] Tunnel exited (code=$code). Reconnecting in 5 seconds... (Ctrl+C to stop)" -ForegroundColor Yellow
    Start-Sleep -Seconds 5
}
