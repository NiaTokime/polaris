<#
.SYNOPSIS
  Local-only convenience launcher for SEISAN Polaris on Windows.
.DESCRIPTION
  If a local Polaris instance (or SSH local port-forward) is already listening on
  127.0.0.1:<Port>, opens it directly in the default browser. Otherwise starts
  runtime/serve.py locally with --open (Demo by default, or Live when -KomariPort is set).
#>
param(
  [int]$Port = 8731,
  [int]$KomariPort = 0,
  [string]$Policy = ""
)

$ErrorActionPreference = "Stop"
$url = "http://127.0.0.1:$Port/"

function Test-LocalPort([int]$p) {
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $iar = $client.BeginConnect("127.0.0.1", $p, $null, $null)
    if ($iar.AsyncWaitHandle.WaitOne(250, $false)) {
      $client.EndConnect($iar)
      return $true
    }
    return $false
  } catch {
    return $false
  } finally {
    $client.Close()
  }
}

if (Test-LocalPort $Port) {
  Write-Host "Polaris already reachable at $url - opening browser..."
  Start-Process $url
  exit 0
}

$root = Split-Path -Parent $PSScriptRoot
$serve = Join-Path $root "runtime\serve.py"
$argsList = @("-B", $serve, "--port", "$Port", "--open")
if ($KomariPort -gt 0) {
  $argsList += @("--komari-port", "$KomariPort")
}
if ($Policy) {
  $argsList += @("--policy", $Policy)
}

$pyCmd = Get-Command py -ErrorAction SilentlyContinue
if ($pyCmd) {
  & $pyCmd.Source -3 @argsList
  exit $LASTEXITCODE
}
$pythonCmd = Get-Command python3, python -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pythonCmd) {
  Write-Error "Python 3.11+ was not found on PATH."
  exit 1
}
& $pythonCmd.Source @argsList
exit $LASTEXITCODE
