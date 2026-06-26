# Smoke test for QueueStorm Investigator backend.
# Run from the project root: powershell -ExecutionPolicy Bypass -File .\test_api.ps1

$ErrorActionPreference = "Stop"
$base = "http://127.0.0.1:8000"
$tmp  = Join-Path $env:TEMP "queuestorm_tests"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

function Write-JsonFile {
    param([string]$Name, [string]$Content)
    $path = Join-Path $tmp $Name
    Set-Content -Path $path -Value $Content -Encoding UTF8
    return $path
}

function Call-Post {
    param([string]$Url, [string]$BodyFile)
    $out = & curl.exe -s -o (Join-Path $tmp "resp.txt") -w "%{http_code}" `
        -X POST $Url `
        -H "Content-Type: application/json; charset=utf-8" `
        --data-binary "@$BodyFile"
    $body = Get-Content (Join-Path $tmp "resp.txt") -Raw
    return [pscustomobject]@{ Status = [int]$out; Body = $body }
}

function Call-Get {
    param([string]$Url)
    $out = & curl.exe -s -o (Join-Path $tmp "resp.txt") -w "%{http_code}" $Url
    $body = Get-Content (Join-Path $tmp "resp.txt") -Raw
    return [pscustomobject]@{ Status = [int]$out; Body = $body }
}

function Expect {
    param([string]$Label, [int]$Actual, [int]$Expected, [string]$Body)
    $ok = $Actual -eq $Expected
    $tag = if ($ok) { "PASS" } else { "FAIL" }
    Write-Host ("[{0}] {1}  status={2} expected={3}" -f $tag, $Label, $Actual, $Expected)
    if (-not $ok) {
        Write-Host "  body: $Body"
    }
}

# ---------------------------------------------------------------------------
# 1. /health
# ---------------------------------------------------------------------------
$r = Call-Get "$base/health"
Expect "GET /health" $r.Status 200 $r.Body
Write-Host "  body: $($r.Body.Trim())"

# ---------------------------------------------------------------------------
# 2. /
# ---------------------------------------------------------------------------
$r = Call-Get "$base/"
Expect "GET /" $r.Status 200 $r.Body
Write-Host "  body: $($r.Body.Trim())"

# ---------------------------------------------------------------------------
# 3. Happy path — valid payload with one transaction
# ---------------------------------------------------------------------------
$happyPath = @'
{
  "ticket_id": "T-1001",
  "complaint": "My transfer was sent to the wrong person.",
  "language": "en",
  "channel": "in_app_chat",
  "user_type": "customer",
  "transaction_history": [
    {
      "transaction_id": "TX-1",
      "timestamp": "2026-06-25T10:00:00Z",
      "type": "transfer",
      "amount": 500,
      "counterparty": "merchant:abc",
      "status": "completed"
    }
  ]
}
'@
$f = Write-JsonFile "happy.json" $happyPath
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (happy)" $r.Status 200 $r.Body
Write-Host "  body: $($r.Body.Trim())"

# ---------------------------------------------------------------------------
# 4. Malformed JSON → 400
# ---------------------------------------------------------------------------
$f = Write-JsonFile "bad.json" "{not json"
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (malformed JSON)" $r.Status 400 $r.Body

# ---------------------------------------------------------------------------
# 5. Missing required field (ticket_id) → 400
# ---------------------------------------------------------------------------
$f = Write-JsonFile "missing.json" '{"complaint":"hello"}'
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (missing ticket_id)" $r.Status 400 $r.Body

# ---------------------------------------------------------------------------
# 6. Missing required field (complaint) → 400
# ---------------------------------------------------------------------------
$f = Write-JsonFile "missing_complaint.json" '{"ticket_id":"T-9"}'
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (missing complaint)" $r.Status 400 $r.Body

# ---------------------------------------------------------------------------
# 7. Empty complaint → 422
# ---------------------------------------------------------------------------
$f = Write-JsonFile "empty.json" '{"ticket_id":"T-2","complaint":""}'
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (empty complaint)" $r.Status 422 $r.Body

# ---------------------------------------------------------------------------
# 8. Bad enum (language) → 422
# ---------------------------------------------------------------------------
$f = Write-JsonFile "bad_enum.json" '{"ticket_id":"T-3","complaint":"hi","language":"fr"}'
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (bad enum)" $r.Status 422 $r.Body

# ---------------------------------------------------------------------------
# 9. No transaction_history → 200 with insufficient_data
# ---------------------------------------------------------------------------
$f = Write-JsonFile "no_history.json" '{"ticket_id":"T-4","complaint":"help me"}'
$r = Call-Post "$base/analyze-ticket" $f
Expect "POST /analyze-ticket (no history)" $r.Status 200 $r.Body

Write-Host ""
Write-Host "Done."
