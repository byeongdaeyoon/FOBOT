# 1225_Claude_Unified20 local server (no Python needed)
#  - serves the dashboard HTML at http://localhost:8824/
#  - proxies Binance public futures API (/fapi/...) -> https://fapi.binance.com (no API key, read only)
#  - saves CSV files sent by the dashboard into .\data  (bt_* files into ..\..\20_* backtest folder)
#  - stop: run 1225_STOP bat (or close this window)
param([int]$Port = 8824)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Data = Join-Path $Root 'data'
New-Item -ItemType Directory -Force -Path $Data | Out-Null
$BtDir = $null
try {
  $base = Split-Path -Parent (Split-Path -Parent $Root)
  $d = Get-ChildItem -Path $base -Directory -Filter '20_*' -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($d) { $BtDir = $d.FullName }
} catch {}
Add-Type -AssemblyName System.Net.Http
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$hc = New-Object System.Net.Http.HttpClient
$hc.Timeout = [TimeSpan]::FromSeconds(20)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$utf8bom = New-Object System.Text.UTF8Encoding($true)
$page = "http://localhost:$Port/1225_Claude_Unified20_WebDash.html"
$l = New-Object System.Net.HttpListener
$l.Prefixes.Add("http://localhost:$Port/")
try { $l.Start() } catch {
  Write-Host "Port $Port is already in use (server already running?). Opening the dashboard only."
  Start-Process $page; Start-Sleep -Seconds 3; exit
}
$Host.UI.RawUI.WindowTitle = "1225_Claude_Unified20 server :$Port (keep open)"
Write-Host "=============================================="
Write-Host " 1225_Claude_Unified20 local server"
Write-Host " Dashboard : $page"
Write-Host " CSV folder: $Data"
if ($BtDir) { Write-Host " Backtest  : $BtDir" }
Write-Host " Keep this window AND the browser tab open."
Write-Host " Stop: 1225_STOP bat"
Write-Host "=============================================="
Start-Process $page
$types = @{ '.html' = 'text/html; charset=utf-8'; '.js' = 'application/javascript; charset=utf-8'; '.css' = 'text/css'; '.csv' = 'text/csv; charset=utf-8'; '.md' = 'text/plain; charset=utf-8'; '.json' = 'application/json'; '.png' = 'image/png' }
function Send($res, [int]$code, [byte[]]$bytes, [string]$ctype) {
  $res.StatusCode = $code; $res.ContentType = $ctype
  $res.Headers['Cache-Control'] = 'no-store'
  $res.ContentLength64 = $bytes.Length
  $res.OutputStream.Write($bytes, 0, $bytes.Length); $res.OutputStream.Close()
}
function SendText($res, [int]$code, [string]$t) { Send $res $code ($utf8.GetBytes($t)) 'text/plain; charset=utf-8' }
while ($l.IsListening) {
  try { $ctx = $l.GetContext() } catch { break }
  $req = $ctx.Request; $res = $ctx.Response
  try {
    $path = $req.Url.AbsolutePath
    if ($path.StartsWith('/fapi/')) {
      $r = $hc.GetAsync('https://fapi.binance.com' + $req.Url.PathAndQuery).Result
      $body = $r.Content.ReadAsByteArrayAsync().Result
      foreach ($h in @('x-mbx-used-weight-1m', 'retry-after')) {
        $v = $null
        if ($r.Headers.TryGetValues($h, [ref]$v)) { $res.Headers[$h] = ($v -join ',') }
      }
      Send $res ([int]$r.StatusCode) $body 'application/json'
      if ([int]$r.StatusCode -eq 429 -or [int]$r.StatusCode -eq 418) { Write-Host (Get-Date -Format 'HH:mm:ss') "API LIMIT" ([int]$r.StatusCode) -ForegroundColor Red }
    }
    elseif ($path -eq '/api/append' -or $path -eq '/api/write') {
      $name = $req.QueryString['file']
      if ($name -notmatch '^[A-Za-z0-9_.-]+\.csv$') { SendText $res 400 'bad file name'; continue }
      $sr = New-Object IO.StreamReader($req.InputStream, [Text.Encoding]::UTF8)
      $text = $sr.ReadToEnd(); $sr.Close()
      $dir = $Data
      if ($name.StartsWith('bt_') -and $BtDir) { $dir = $BtDir }
      $file = Join-Path $dir $name
      $exists = Test-Path -LiteralPath $file
      $append = ($path -eq '/api/append')
      if ($text.StartsWith('__HDR__')) {
        $nl = $text.IndexOf("`n")
        if ($append -and $exists) { $text = $text.Substring($nl + 1) } else { $text = $text.Substring(7) }
      }
      if ($append -and $exists) { [IO.File]::AppendAllText($file, $text, $utf8) }
      else { [IO.File]::WriteAllText($file, $text, $utf8bom) }
      SendText $res 200 'ok'
    }
    elseif ($path -eq '/api/stop') {
      SendText $res 200 'stopping'
      Write-Host 'STOP received. Bye.'
      $l.Stop(); break
    }
    else {
      $rel = [Uri]::UnescapeDataString($path.TrimStart('/'))
      if ($rel -eq '') { $rel = '1225_Claude_Unified20_WebDash.html' }
      $f = [IO.Path]::GetFullPath((Join-Path $Root $rel))
      if ($f.StartsWith($Root) -and (Test-Path -LiteralPath $f -PathType Leaf)) {
        $ext = [IO.Path]::GetExtension($f).ToLower()
        $ct = $types[$ext]; if (-not $ct) { $ct = 'application/octet-stream' }
        Send $res 200 ([IO.File]::ReadAllBytes($f)) $ct
      } else { SendText $res 404 'not found' }
    }
  } catch {
    Write-Host (Get-Date -Format 'HH:mm:ss') 'ERROR' $_.Exception.Message -ForegroundColor Yellow
    try { SendText $res 500 $_.Exception.Message } catch {}
  }
}
