param([switch]$Gpu, [switch]$Stop, [switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$mode = if ($Gpu) { "gpu" } else { "cpu" }
$envDir = if ($Gpu) { ".venv-gpu" } else { ".venv" }
$python = Join-Path $PSScriptRoot "$envDir\Scripts\python.exe"
$worker = Join-Path $PSScriptRoot "worker.py"
$ports = if ($Gpu) { @(8001,8502) } else { @(8000,8501) }
$roles = @("api","dashboard")
for ($i=0; $i -lt 2; $i++) {
    if ($i -eq 1 -and !$Stop) { break }
    $role = $roles[$i]
    $port = $ports[$i]
    $argsText = '"{0}" {1} {2}' -f $worker,$role,$mode
    $owner = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($owner) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.OwningProcess)"
        if (-not ($proc.CommandLine -and $proc.CommandLine.TrimEnd().EndsWith($argsText,[StringComparison]::OrdinalIgnoreCase))) {
            if ($Stop) { continue }
            throw "Port $port is occupied by another application."
        }
        if ($Stop) { Stop-Process -Id $proc.ProcessId; continue }
    } elseif ($Stop) { continue }
    else {
        if (!(Test-Path -LiteralPath $python)) { throw "Set up $envDir using README.md first." }
        $launched = Start-Process -FilePath $python -ArgumentList $argsText -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
    }
    $path = if ($i -eq 0) { "/openapi.json" } else { "/_stcore/health" }
    $ready = $false
    for ($attempt=0; $attempt -lt 60; $attempt++) {
        if (!$owner -and $launched.HasExited) { throw "$role exited during startup on port $port." }
        try { $ready = (Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$port$path" -TimeoutSec 1).StatusCode -eq 200 } catch {}
        if ($ready) { break }
        Start-Sleep -Milliseconds 500
    }
    if (!$ready) { throw "$role failed its readiness check on port $port." }
}
if (!$Stop) {
    $url = "http://127.0.0.1:$($ports[0])/"
    $page = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
    if ($page.Content -notmatch 'id="source-form"') { throw "Restart this project's workers using -Stop, then run the launcher again." }
    Write-Output "Dashboard $url   API http://127.0.0.1:$($ports[0])/docs"
    if (!$NoBrowser) { Start-Process $url }
}
