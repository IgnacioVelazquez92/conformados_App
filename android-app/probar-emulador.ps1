param([switch]$SinCompilar)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$tooling = Join-Path $PSScriptRoot '.tooling'
New-Item -ItemType Directory -Path $tooling -Force | Out-Null
$python = Join-Path $projectRoot '.venv/Scripts/python.exe'
$sdk = Join-Path $env:LOCALAPPDATA 'Android/Sdk'
$adb = Join-Path $sdk 'platform-tools/adb.exe'
$emulator = Join-Path $sdk 'emulator/emulator.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Falta .venv con requirements.txt instalado.' }
if (-not (Test-Path -LiteralPath $adb)) { throw 'Falta Android SDK en LocalAppData/Android/Sdk.' }

$healthUrl = 'http://127.0.0.1:8020/demo/health/'
$ready = $false
try { $ready = (Invoke-RestMethod $healthUrl -TimeoutSec 2).mode -eq 'conformados-emulator-demo' } catch {}
if (-not $ready) {
    if (Get-NetTCPConnection -LocalPort 8020 -State Listen -ErrorAction SilentlyContinue) { throw 'El puerto 8020 esta ocupado por otro servicio.' }
    Start-Process -FilePath $python -ArgumentList @('-u', 'tools/emulator_backend.py') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $tooling 'backend.log') -RedirectStandardError (Join-Path $tooling 'backend-error.log') | Out-Null
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try { $ready = (Invoke-RestMethod $healthUrl -TimeoutSec 2).mode -eq 'conformados-emulator-demo' } catch {}
        if ($ready) { break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "No inicio la demo. Revisar $tooling/backend-error.log" }
}
Write-Host 'Backend local listo. Datos y archivos solo en memoria.'

if (-not $SinCompilar) {
    $env:JAVA_HOME = 'C:/Program Files/Android/Android Studio/jbr'
    $env:GRADLE_USER_HOME = Join-Path $PSScriptRoot '.gradle'
    Push-Location $PSScriptRoot
    try { & ./gradlew.bat :app:assembleDebug --console=plain --no-daemon --max-workers=2; if ($LASTEXITCODE -ne 0) { throw 'Fallo la compilacion Android.' } }
    finally { Pop-Location }
}
$device = (& $adb devices | Where-Object { $_ -match '^emulator-\d+\s+device' } | Select-Object -First 1) -replace '\s+device.*$', ''
if (-not $device) {
    # Ventana visible para que el usuario pueda operar el emulador solicitado.
    Start-Process -FilePath $emulator -ArgumentList @('-avd','Medium_Phone_API_37.0','-no-snapshot','-read-only','-gpu','swiftshader_indirect') -WindowStyle Normal | Out-Null
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        $device = (& $adb devices | Where-Object { $_ -match '^emulator-\d+\s+device' } | Select-Object -First 1) -replace '\s+device.*$', ''
        if ($device -and ((& $adb -s $device shell getprop sys.boot_completed 2>$null) -match '1')) { break }
        Start-Sleep -Seconds 2
    }
}
if (-not $device) { throw 'No hay emulador disponible.' }
& $adb -s $device reverse tcp:8020 tcp:8020
& $adb -s $device install -r (Join-Path $PSScriptRoot 'app/build/outputs/apk/debug/app-debug.apk')
if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar la app.' }
& $adb -s $device shell mkdir -p /sdcard/Pictures
& $adb -s $device push (Join-Path $tooling 'conformado-demo.jpg') /sdcard/Pictures/conformado-demo.jpg
& $adb -s $device shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/Pictures/conformado-demo.jpg
& $adb -s $device shell am force-stop com.conformados.app
& $adb -s $device shell am start -W -n com.conformados.app/.MainActivity --es servidor_prueba http://127.0.0.1:8020/
Write-Host 'LISTO: emulador conectado. Remito 00009-00028315 o 00009-00028316. Foto en Imagenes: conformado-demo.jpg'
Write-Host 'Panel para validar/observar/rechazar: http://127.0.0.1:8020/demo/'
