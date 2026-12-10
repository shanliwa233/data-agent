$ErrorActionPreference = 'Stop'
$out = bash -c "OIDC_USERNAME=analyst01 OIDC_PASSWORD='Analyst@12345' bash scripts/dev/oidc-token.sh" 2>$null
$json = ($out | Select-String '^\{').Line | Select-Object -Last 1
$token = ($json | ConvertFrom-Json).access_token
$questions = @(
  '昨天各主播的支付GMV是多少',
  '近7天各主播的退款率是多少',
  '昨天各主播的GPM是多少',
  '昨天各主播的客单价是多少',
  '昨天各主播的平均开播时长是多少分钟'
)
foreach ($q in $questions) {
  $body = @{question=$q; datasource_id='live_dw'} | ConvertTo-Json
  $r = Invoke-RestMethod -Method Post -Uri 'http://localhost:8080/api/v1/ask' -Headers @{Authorization="Bearer $token"} -ContentType 'application/json' -Body $body
  $raw = curl.exe -sS --max-time 75 -N -H "Authorization: Bearer $token" "http://localhost:8080$($r.stream_url)"
  $done = ($raw -split "`n" | Where-Object { $_ -like 'data: *"event": "done"*' } | Select-Object -Last 1)
  if (-not $done) {
    $err = ($raw -split "`n" | Where-Object { $_ -like 'data: *"event": "error"*' -or $_ -like 'data: *"event": "clarify"*' } | Select-Object -Last 1)
    Write-Output ("FAIL | {0} | {1}" -f $q, $err)
    continue
  }
  $payload = ($done.Substring(6) | ConvertFrom-Json).payload
  Write-Output ("OK | {0} | rows={1} | {2}" -f $q, $payload.row_count, ($payload.rows | ConvertTo-Json -Compress -Depth 4))
}