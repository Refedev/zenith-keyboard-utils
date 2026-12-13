# Elevated ViGEmBus kernel driver installer for ZENITH PRO Xbox 360 Emulator
$ErrorActionPreference = "Stop"

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Yonetici izni isteniyor (UAC)..." -ForegroundColor Yellow
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"") -Verb RunAs
    exit 0
}

Write-Host "ViGEmBus sanal Xbox 360 surucusu kuruluyor..." -ForegroundColor Cyan

$installed = $false
if (Get-Command winget -ErrorAction SilentlyContinue) {
    try {
        & winget install --id ViGEm.ViGEmBus -e --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -eq 0) {
            $installed = $true
        }
    } catch {
        Write-Warning "winget kurulumu basarisiz oldu, MSI yedegine geciliyor..."
    }
}

if (-not $installed) {
    $msiPath = Join-Path $env:TEMP "ViGEmBusSetup_x64.msi"
    Write-Host "ViGEmBusSetup_x64.msi indiriliyor..." -ForegroundColor Cyan
    python -c "
import urllib.request, tarfile, io, json, pathlib
with urllib.request.urlopen('https://pypi.org/pypi/vgamepad/json', timeout=15) as r:
    d = json.loads(r.read())
tar_url = d['releases']['0.2.0'][0]['url']
with urllib.request.urlopen(tar_url, timeout=30) as r:
    raw = r.read()
with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tf:
    data = tf.extractfile('vgamepad-0.2.0/vgamepad/win/vigem/install/x64/ViGEmBusSetup_x64.msi').read()
pathlib.Path(r'$msiPath').write_bytes(data)
"
    Start-Process -FilePath "msiexec.exe" -ArgumentList @("/i", "`"$msiPath`"", "/passive", "/norestart") -Wait
}

Write-Host ""
Write-Host "Kurulum tamamlandi! Arayuzde 'Yeniden Baglan' butonuna tiklayin." -ForegroundColor Green
Start-Sleep -Seconds 3
