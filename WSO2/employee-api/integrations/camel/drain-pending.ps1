# Run while Camel and both APIs are UP. Stops on partial/error rather than looping indefinitely.
param([int]$MaxRuns=30)
$ErrorActionPreference = 'Stop'
for ($i=1; $i -le $MaxRuns; $i++) {
    $r=Invoke-RestMethod -Uri 'http://127.0.0.1:8080/integrations/attendance/run' -Method Post -ContentType 'application/json' -Body '{}' -TimeoutSec 610
    $r | ConvertTo-Json -Depth 8
    if ($r.status -eq 'NO_RECORDS') { break }
    if ($r.status -ne 'COMPLETED') { throw 'Partial/error result; inspect logs before retrying.' }
    if ($r.pending_not_selected -eq 0) { Write-Host 'Selected backlog acknowledged; verify a new NO_RECORDS run.'; break }
}
