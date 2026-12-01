<#
.SYNOPSIS
    Local preflight check for the D365, Fabric Link & OneLake Tiered Policy Platform Demo.

.DESCRIPTION
    Validates local CLI tools (Azure CLI, Power Platform CLI, Python), verifies .gitignore
    protections for local runtime manifests, and optionally checks local env-manifest.json
    structure without printing any tokens, secrets, or tenant-identifying values.

.PARAMETER ManifestPath
    Optional path to the local gitignored env-manifest.json (defaults to ./env-manifest.json).

.PARAMETER CheckAuth
    If specified, verifies whether Azure CLI has an active signed-in session (redacting IDs).

.EXAMPLE
    .\scripts\setup-checks.ps1
    .\scripts\setup-checks.ps1 -ManifestPath .\env-manifest.json -CheckAuth
#>
[CmdletBinding()]
param(
    [string]$ManifestPath = (Join-Path (Split-Path -Parent $PSScriptRoot) "env-manifest.json"),
    [switch]$CheckAuth
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$script:Failures = 0
$script:Warnings = 0

function Write-CheckResult {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][ValidateSet("PASS", "WARN", "FAIL")][string]$Status,
        [Parameter(Mandatory)][string]$Message
    )
    $color = switch ($Status) {
        "PASS" { "Green" }
        "WARN" { "Yellow" }
        "FAIL" { "Red" }
    }
    Write-Host ("[{0}] {1}: {2}" -f $Status, $Name, $Message) -ForegroundColor $color
    if ($Status -eq "FAIL") { $script:Failures++ }
    if ($Status -eq "WARN") { $script:Warnings++ }
}

Write-Host "=== D365 + Fabric Link + OneLake Demo: Environment Preflight Checks ===" -ForegroundColor Cyan

# 1. Check Python 3.10+ (supports PATH python or uv-managed Python)
$pythonFound = $false
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) { $pythonCmd = Get-Command python3 -ErrorAction SilentlyContinue }
if ($pythonCmd) {
    try {
        $pyVer = (& $pythonCmd.Source --version 2>&1) -join " "
        if ($pyVer -match "Python\s+(\d+)\.(\d+)") {
            $pythonFound = $true
            $major = [int]$Matches[1]
            $minor = [int]$Matches[2]
            if ($major -gt 3 -or ($major -eq 3 -and $minor -ge 10)) {
                Write-CheckResult -Name "Python" -Status "PASS" -Message "Found $pyVer"
            } else {
                Write-CheckResult -Name "Python" -Status "WARN" -Message "Found $pyVer (Python 3.10+ recommended)"
            }
        }
    } catch { }
}
if (-not $pythonFound) {
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        $uvPy = (& $uvCmd.Source python list --only-installed 2>$null) -join "`n"
        if ($uvPy -match "cpython-(3\.\d+\.\d+)") {
            $pythonFound = $true
            Write-CheckResult -Name "Python" -Status "PASS" -Message "Found uv-managed Python $($Matches[1]) (run via 'uv run --no-project python ...')."
        }
    }
}
if (-not $pythonFound) {
    Write-CheckResult -Name "Python" -Status "WARN" -Message "Python 3.10+ not found on PATH (required for local data generation, purge runner, TCO model, and tests)."
}

# 2. Check Azure CLI (az)
$azCmd = Get-Command az -ErrorAction SilentlyContinue
if ($azCmd) {
    Write-CheckResult -Name "Azure CLI (az)" -Status "PASS" -Message "Installed at $($azCmd.Source)"
    if ($CheckAuth) {
        try {
            $acctJson = & az account show --query "{state:state,cloudName:cloudName}" -o json 2>$null
            if ($LASTEXITCODE -eq 0 -and $acctJson) {
                $acct = $acctJson | ConvertFrom-Json
                Write-CheckResult -Name "Azure CLI Auth" -Status "PASS" -Message "Active session detected (state=$($acct.state), cloud=$($acct.cloudName); tenant/subscription IDs redacted)."
            } else {
                Write-CheckResult -Name "Azure CLI Auth" -Status "WARN" -Message "Not logged in. Run: az login --tenant <ENTRA_TENANT_GUID>"
            }
        } catch {
            Write-CheckResult -Name "Azure CLI Auth" -Status "WARN" -Message "Could not query Azure CLI auth context."
        }
    }
} else {
    Write-CheckResult -Name "Azure CLI (az)" -Status "WARN" -Message "Not found on PATH (needed for Entra auth and Fabric capacity checks)."
}

# 3. Check Power Platform CLI (pac)
$pacCmd = Get-Command pac -ErrorAction SilentlyContinue
if ($pacCmd) {
    Write-CheckResult -Name "Power Platform CLI (pac)" -Status "PASS" -Message "Installed at $($pacCmd.Source)"
} else {
    Write-CheckResult -Name "Power Platform CLI (pac)" -Status "WARN" -Message "Optional: pac CLI not installed (Web API Python scripts work without pac)."
}

# 4. Verify .gitignore protections
$gitignorePath = Join-Path $repoRoot ".gitignore"
if (Test-Path $gitignorePath) {
    $giContent = Get-Content -Path $gitignorePath -Raw
    $requiredIgnores = @("env-manifest.json", ".env", "evidence/", "data/")
    $missingIgnores = @($requiredIgnores | Where-Object { $giContent -notmatch [regex]::Escape($_) })
    if ($missingIgnores.Count -eq 0) {
        Write-CheckResult -Name ".gitignore Guardrails" -Status "PASS" -Message "Local manifest, secrets, data, and evidence directories are ignored."
    } else {
        Write-CheckResult -Name ".gitignore Guardrails" -Status "FAIL" -Message ("Missing required .gitignore entries: " + ($missingIgnores -join ", "))
    }
} else {
    Write-CheckResult -Name ".gitignore Guardrails" -Status "FAIL" -Message ".gitignore file is missing."
}

# 5. Validate sanitized template exists and has no real GUIDs
$exampleManifest = Join-Path $repoRoot "config\env-manifest.example.json"
if (Test-Path $exampleManifest) {
    try {
        $exampleObj = Get-Content -Path $exampleManifest -Raw | ConvertFrom-Json
        $rawExample = Get-Content -Path $exampleManifest -Raw
        $guidRegex = '\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b'
        if ($rawExample -match $guidRegex) {
            Write-CheckResult -Name "Template Sanitization" -Status "FAIL" -Message "config/env-manifest.example.json contains a literal GUID; replace with <PLACEHOLDER>."
        } else {
            Write-CheckResult -Name "Template Sanitization" -Status "PASS" -Message "config/env-manifest.example.json is valid JSON with placeholder tokens only."
        }
    } catch {
        Write-CheckResult -Name "Template Sanitization" -Status "FAIL" -Message "config/env-manifest.example.json is not valid JSON."
    }
} else {
    Write-CheckResult -Name "Template Sanitization" -Status "FAIL" -Message "config/env-manifest.example.json not found."
}

# 6. Check approved Microsoft package-manager proxy configuration
$hasPipProxy = (-not [string]::IsNullOrWhiteSpace($env:PIP_INDEX_URL)) -or (Test-Path (Join-Path $repoRoot "pip.ini")) -or (Test-Path (Join-Path $repoRoot "pip.conf"))
$hasUvProxy = (-not [string]::IsNullOrWhiteSpace($env:UV_DEFAULT_INDEX)) -or (Test-Path (Join-Path $repoRoot "uv.toml"))
$hasNpmProxy = (-not [string]::IsNullOrWhiteSpace($env:NPM_CONFIG_REGISTRY)) -or (Test-Path (Join-Path $repoRoot ".npmrc"))
if ($hasPipProxy -or $hasUvProxy -or $hasNpmProxy) {
    Write-CheckResult -Name "Package-Manager Proxy Policy" -Status "PASS" -Message "Local approved proxy/feed configuration detected (values intentionally redacted)."
} else {
    Write-CheckResult -Name "Package-Manager Proxy Policy" -Status "WARN" -Message "No local proxy config detected. Before installing npm/pip/uv packages, configure the approved Microsoft proxy via .env, .npmrc, or uv.toml (see *.example templates)."
}

# 7. Validate local env-manifest.json if present (never print actual values!)
if (Test-Path $ManifestPath) {
    try {
        $localManifest = Get-Content -Path $ManifestPath -Raw | ConvertFrom-Json
        $hasOrgUrl = ($null -ne $localManifest.dataverse) -and (-not [string]::IsNullOrWhiteSpace($localManifest.dataverse.orgUrl)) -and ($localManifest.dataverse.orgUrl -notmatch "<YOUR_ORG>")
        $hasWorkspace = ($null -ne $localManifest.fabric) -and (-not [string]::IsNullOrWhiteSpace($localManifest.fabric.coreWorkspaceId)) -and ($localManifest.fabric.coreWorkspaceId -notmatch "<CORE_WORKSPACE_GUID>")
        if ($hasOrgUrl -and $hasWorkspace) {
            Write-CheckResult -Name "Local env-manifest.json" -Status "PASS" -Message "Present and populated (values intentionally redacted from console output)."
        } else {
            Write-CheckResult -Name "Local env-manifest.json" -Status "WARN" -Message "File exists but still contains placeholder tokens for Dataverse orgUrl or Fabric workspace ID."
        }
    } catch {
        Write-CheckResult -Name "Local env-manifest.json" -Status "FAIL" -Message "Local env-manifest.json exists but is not valid JSON."
    }
} else {
    Write-CheckResult -Name "Local env-manifest.json" -Status "WARN" -Message "Not yet created (offline/scaffold mode). Copy config/env-manifest.example.json to env-manifest.json before live deployment."
}

Write-Host ""
Write-Host ("Preflight Summary: {0} failure(s), {1} warning(s)." -f $script:Failures, $script:Warnings) -ForegroundColor Cyan

if ($script:Failures -gt 0) {
    exit 1
}
exit 0
