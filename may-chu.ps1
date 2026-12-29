# Dang ky phan mem chay nen cung may chu. Chay qua TU-CHAY-CUNG-MAY-CHU.bat bang quyen administrator.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'DatVatTu'
$port = 8080
$dir = $PSScriptRoot
$service = '*S-1-5-19'      # LOCAL SERVICE, tai khoan it quyen co san cua Windows

$exe = Join-Path $dir 'DatVatTu.exe'      # ban dong goi, khong can Python
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $name
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    # File .exe chay thanh hai tien trinh, Windows chi dung tien trinh dau.
    Get-Process | Where-Object { $_.Path -eq $exe } | Stop-Process -Force -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 10; $i++) {
        if (-not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 1
    }
}
Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if ($Remove) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Da tat tu chay, nhung cong $port van dang duoc dung. Neu cua so den con mo thi dong lai."
        exit 1
    }
    Write-Host 'Da tat che do tu chay. Du lieu van con nguyen trong thu muc data.'
    exit 0
}

$packed = Test-Path $exe
$python = Join-Path $dir '.venv\Scripts\python.exe'
if (-not $packed -and -not (Test-Path $python)) {
    Write-Host 'Hay mo CHAY-PHAN-MEM.bat mot lan de cai dat truoc, roi chay lai file nay.'
    exit 1
}
Start-Sleep -Seconds 2
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Cong $port dang duoc dung. Dong cua so den cua phan mem roi chay lai file nay."
    exit 1
}

$base = $dir
if (-not $packed) {
    $base = ((Get-Content (Join-Path $dir '.venv\pyvenv.cfg')) -match '^home\s*=' | Select-Object -First 1) -replace '^home\s*=\s*', ''
}
if ($base -like '*\WindowsApps*') {
    Write-Host 'Python cai tu Microsoft Store khong chay nen duoc.'
    Write-Host 'Cai Python tu python.org, xoa thu muc .venv, mo lai CHAY-PHAN-MEM.bat roi chay lai file nay.'
    exit 1
}
$data = Join-Path $dir 'data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
foreach ($grant in @(@($base, 'RX'), @($dir, 'RX'), @($data, 'M'))) {
    icacls $grant[0] /grant ($service + ':(OI)(CI)' + $grant[1]) /T /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "Chua cap duoc quyen cho $($grant[0]). Van tiep tuc." }
}

if ($packed) {
    $action = New-ScheduledTaskAction -Execute $exe -Argument '--khong-mo-web' -WorkingDirectory $dir
} else {
    $action = New-ScheduledTaskAction -Execute $python -Argument '-X utf8 app.py' -WorkingDirectory $dir
}
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId 'LOCALSERVICE' -LogonType ServiceAccount
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
New-NetFirewallRule -DisplayName $name -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow -Profile Domain, Private | Out-Null
Start-ScheduledTask -TaskName $name

for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 1
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Phan mem dang chay nen tai http://localhost:$port va se tu bat cung may chu."
        Write-Host "May khac mo dia chi: http://${env:COMPUTERNAME}:$port"
        if (Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq 'Public' }) {
            Write-Host 'LUU Y: mang nay dang o che do Public nen may khac chua vao duoc.'
            Write-Host 'Mo Settings, Network, chon mang dang dung va doi sang Private.'
        }
        Start-Process "http://localhost:$port" -ErrorAction SilentlyContinue
        exit 0
    }
}
Write-Host 'Da dang ky nhung phan mem chua len. Xem file data\vattu.log va gui cho nguoi ho tro.'
exit 1
