# loopMIDI installer for DAW virtual MIDI loopback ports (FL Studio, Ableton, Reaper, etc.)
$ErrorActionPreference = "Stop"

Write-Host "Tobias Erichsen loopMIDI kuruluyor..." -ForegroundColor Cyan

if (Get-Command winget -ErrorAction SilentlyContinue) {
    & winget install --id TobiasErichsen.loopMIDI -e --accept-package-agreements --accept-source-agreements
} else {
    Write-Warning "winget bulunamadi. Lutfen https://www.tobias-erichsen.de/software/loopmidi.html adresinden loopMIDI indirip kurun."
    exit 1
}

Write-Host ""
Write-Host "Kurulum tamamlandi!" -ForegroundColor Green
Write-Host "1) loopMIDI uygulamasini acip 'ZENITH PRO MIDI' adinda bir port ekleyin (+)." -ForegroundColor Yellow
Write-Host "2) Tarayici arayuzunde 'Portlari Yenile' butonuna tiklayin." -ForegroundColor Yellow
Start-Sleep -Seconds 3
