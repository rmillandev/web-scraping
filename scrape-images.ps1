param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string[]]$Url,

    [string]$Output = "downloads",

    [int]$Limit = 0,

    [int]$Timeout = 20,

    [double]$Delay = 0.25,

    [int]$MinBytes = 0,

    [switch]$DryRun,

    [switch]$Overwrite,

    [switch]$Flat
)

$ErrorActionPreference = "Stop"

$localPython = Join-Path $PSScriptRoot ".tools\python-3.14.6\python.exe"
if (Test-Path -LiteralPath $localPython) {
    $python = $localPython
} else {
    $python = "python"
}

$script = Join-Path $PSScriptRoot "image_scraper.py"
$arguments = @(
    $script,
    "--output", $Output,
    "--timeout", $Timeout,
    "--delay", $Delay,
    "--min-bytes", $MinBytes
)

if ($Limit -gt 0) {
    $arguments += @("--limit", $Limit)
}

if ($DryRun) {
    $arguments += "--dry-run"
}

if ($Overwrite) {
    $arguments += "--overwrite"
}

if ($Flat) {
    $arguments += "--flat"
}

$arguments += $Url

& $python @arguments
