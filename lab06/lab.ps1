param(
    [ValidateSet('prepare','run','status','fault','restore','collect','stop','plan')]
    [string]$Action='plan',
    [string]$Case,
    [switch]$Build
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$base = 'http://127.0.0.1:8060'
$plan = Get-Content -LiteralPath .\cases.json -Raw | ConvertFrom-Json
if ($Action -eq 'plan') { $plan | Format-Table -AutoSize; return }

function Invoke-LabCompose {
    & docker compose -p lab06 -f .\docker-compose.yml --env-file .\.run.env @args
    if ($LASTEXITCODE -ne 0) { throw "Compose failed ($LASTEXITCODE)" }
}
function Read-LabStats {
    Invoke-RestMethod -Uri "$base/stats" -TimeoutSec 6
}
function Save-LabStats([string]$label) {
    $s = Read-LabStats
    if ($s.run -ne $runId) { throw 'Wrong service or run ID.' }
    $s | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath "$dir/$label.json" -Encoding UTF8
    $s | ConvertTo-Json -Depth 8
}
function Wait-LabReady {
    Write-Host 'Waiting for the catalog service and its 100,000 products...'
    foreach ($attempt in 1..90) {
        if ($attempt % 3 -eq 1) {
            $exited = Invoke-LabCompose ps -a --status exited -q catalog-service
            if ($exited) {
                Invoke-LabCompose logs --tail 60 catalog-service db | Out-Host
                throw 'Catalog stopped during startup. See the startup logs above.'
            }
        }
        try {
            $s = Read-LabStats
            if ($s.run -eq $runId) { return }
        } catch { }
        Start-Sleep -Seconds 2
    }
    Invoke-LabCompose logs --tail 60 catalog-service db | Out-Host
    throw 'Catalog did not become ready. See the startup logs above.'
}

if ($Action -eq 'prepare') {
    $spec = $plan | Where-Object { $_.case -eq $Case }
    if (-not $spec) { throw 'Select a case listed by .\lab.ps1 plan' }
    if (Test-Path .\.run.env) {
        $old = Get-Content .\.run.env | Where-Object { $_ -like 'RUN_ID=*' }
        if ($old) {
            $oldId = $old.Substring(7)
            if (Test-Path -LiteralPath "evidence/$oldId/running") { throw 'The previous load is still marked running.' }

        }
    }
    $runId = 'c' + $spec.case + '-' + [guid]::NewGuid().ToString('N').Substring(0,10)
    $dir = "evidence/$runId"
    New-Item -Path $dir -ItemType Directory -Force | Out-Null
    @("RUN_ID=$runId","LAB_MODE=$($spec.mode)",
        "LAB_TTL=$($spec.ttl)","LAB_JITTER=$($spec.jitter)","LAB_SINGLE=$($spec.single)","LAB_DELAY=$($spec.delay_ms)") |
        Set-Content .\.run.env -Encoding Ascii
    $spec | ConvertTo-Json | Set-Content "$dir/config.json" -Encoding UTF8
    if ($Build) { Invoke-LabCompose up -d --build } else { Invoke-LabCompose up -d }
    Wait-LabReady
    Invoke-LabCompose exec -T redis redis-cli SET lab06:active $runId
    Save-LabStats 'initial'
    Write-Host "Ready for case $Case. Grafana http://localhost:3060"
    return
}
if (-not (Test-Path .\.run.env)) { throw 'Run prepare first.' }
$runId = (Get-Content .\.run.env | Where-Object { $_ -like 'RUN_ID=*' }).Substring(7)
if ($runId -notmatch '^c[a-z0-9]+-[a-f0-9]{10}$') { throw 'Invalid run ID' }
$dir = "evidence/$runId"
$spec = Get-Content "$dir/config.json" -Raw | ConvertFrom-Json
if ($Action -eq 'stop') { Invoke-LabCompose stop; return }
if ($Action -eq 'restore') {
    Invoke-LabCompose start redis
    Start-Sleep -Seconds 3
    Save-LabStats 'restored'
    return
}
if ($Action -eq 'status') { Read-LabStats | ConvertTo-Json -Depth 8; return }
if ($Action -eq 'run') {
    $s = Read-LabStats
    if ($s.run -ne $runId -or $s.first_request -or (Test-Path "$dir/k6.json")) { throw 'Use prepare to get a new run before sending load.' }
    if (-not (Get-Command k6 -ErrorAction SilentlyContinue)) { throw 'Install k6 on the host first.' }
    New-Item "$dir/running" -ItemType File -ErrorAction Stop | Out-Null
    try {
        Write-Host "Case $($spec.case) - $($spec.rps) RPS for $($spec.seconds)s"
        & k6 run -e "BASE=$base" -e "RPS=$($spec.rps)" -e "SECONDS=$($spec.seconds)" -e "IDS=$($spec.ids)" -e "RESULT=$dir/k6.json" .\load.js
        if ($LASTEXITCODE -ne 0) { throw 'k6 failed' }
        Save-LabStats 'end'
    } finally { Remove-Item -LiteralPath "$dir/running" -ErrorAction SilentlyContinue }
    Write-Host "Saved $dir. Capture Grafana and run collect."
    return
}
if ($Action -eq 'fault') {
    if ($spec.fault -notin @('kill','flushall')) { throw 'No fault in this case.' }
    if (Test-Path "$dir/before-fault.json") { throw 'Fault already attempted in this run.' }
    $tag = Invoke-LabCompose exec -T redis redis-cli --raw GET lab06:active
    if ($tag -ne $runId) { throw 'Wrong Redis instance or run ID.' }
    Write-Host "Armed $($spec.fault) for $runId at $($spec.at) seconds. Start run in the other window."
    do {
        $s = Read-LabStats
        if ($s.run -ne $runId) { throw 'Run changed' }
        if ($s.first_request) { $elapsed = $s.now - $s.first_request } else { $elapsed = -1 }
        if ($elapsed -lt $spec.at) { Start-Sleep -Milliseconds 250 }
    } while ($elapsed -lt $spec.at)
    if ($elapsed -gt $spec.at + 3 -or -not (Test-Path "$dir/running")) { throw 'Timing window missed. Prepare a fresh case.' }
    $s | ConvertTo-Json -Depth 8 | Set-Content "$dir/before-fault.json" -Encoding UTF8
    Invoke-LabCompose kill redis
    Save-LabStats 'after-fault'
    if ($spec.fault -eq 'kill') { Write-Host 'Run .\lab.ps1 restore at the time specified in README.md.' }
    return
}

if ($Action -eq 'collect') {
    if (-not (Test-Path "$dir/k6.json")) { throw 'Finish the load test first.' }
    $stamp = Get-Date -Format 'HHmmssfff'
    Save-LabStats "sample-$stamp"
    Invoke-LabCompose logs --no-color --tail 60 catalog-service redis | Set-Content "$dir/services-$stamp.log" -Encoding UTF8
    Invoke-LabCompose ps -a | Set-Content "$dir/containers-$stamp.txt" -Encoding UTF8
    $sql = "SELECT COUNT(*) AS products FROM products;"
    Invoke-LabCompose exec -T db psql -U lab06 -d lab06 -c $sql | Tee-Object "$dir/sql-$stamp.txt"
    Copy-Item "$dir/sample-$stamp.json" "$dir/collected.json"
    Write-Host "Evidence saved in $dir. Previous samples are retained."
}
