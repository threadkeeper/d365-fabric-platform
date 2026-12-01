<#
.SYNOPSIS
    Automated open-source sanitization and secret scanner gate.

.DESCRIPTION
    Scans all publishable files in the repository and exits with non-zero status (1) if ANY
    literal GUIDs, live tenant/org URLs, secrets/tokens, confidential classification markers,
    or custom local blocklist terms are detected. Also enforces required .gitignore protections.

.PARAMETER BlocklistPath
    Optional path to a gitignored local blocklist file (.sanitize-blocklist.local.txt) where
    the repository owner may list engagement-specific terms (one per line) to assert zero leakage.

.EXAMPLE
    .\scripts\sanitize-check.ps1
#>
[CmdletBinding()]
param(
    [string]$BlocklistPath = (Join-Path (Split-Path -Parent $PSScriptRoot) ".sanitize-blocklist.local.txt")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$findings = New-Object System.Collections.Generic.List[string]

Write-Host "=== Open-Source Sanitization & Secret Scanner Gate ===" -ForegroundColor Cyan

# 1. Verify .gitignore exists and excludes all sensitive/local paths
$gitignorePath = Join-Path $repoRoot ".gitignore"
if (-not (Test-Path $gitignorePath)) {
    $findings.Add("[GITIGNORE] Missing .gitignore file at repository root.")
} else {
    $giContent = Get-Content -Path $gitignorePath -Raw
    $requiredIgnores = @(
        "AgentResearch.md",
        "DemoTechnical.md",
        "env-manifest.json",
        ".env",
        "evidence/",
        "data/",
        ".npmrc",
        "uv.toml",
        ".sanitize-blocklist.local.txt"
    )
    foreach ($entry in $requiredIgnores) {
        if ($giContent -notmatch [regex]::Escape($entry)) {
            $findings.Add("[GITIGNORE] Required ignore entry missing from .gitignore: $entry")
        }
    }
}

# 2. Gather publishable files (exclude gitignored folders/files and binary artifacts)
$excludedDirs = @(".git", ".venv", "venv", "node_modules", "__pycache__", "evidence", "data", "logs", "secrets")
$excludedExactFiles = @(
    "AgentResearch.md",
    "DemoTechnical.md",
    "env-manifest.json",
    ".env",
    ".npmrc",
    "pip.conf",
    "pip.ini",
    "uv.toml",
    ".sanitize-blocklist.local.txt",
    "sanitize-check.ps1"
)
$binaryExtensions = @(".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".parquet", ".pfx", ".pem", ".key", ".pyc")

$files = Get-ChildItem -Path $repoRoot -Recurse -File -Force | Where-Object {
    $full = $_.FullName
    $rel = $full.Substring($repoRoot.Length).TrimStart('\', '/')
    $segments = $rel -split '[\\/]'
    $inExcludedDir = $false
    foreach ($seg in $segments) {
        if ($excludedDirs -contains $seg) { $inExcludedDir = $true; break }
    }
    if ($inExcludedDir) { return $false }
    if ($excludedExactFiles -contains $_.Name) { return $false }
    if ($_.Name -like "*.confidential.md" -or $_.Name -like "*.private.md" -or $_.Name -like "*.local.md") { return $false }
    if ($_.Name -like ".env.*" -and $_.Name -ne ".env.example") { return $false }
    if ($binaryExtensions -contains $_.Extension.ToLowerInvariant()) { return $false }
    return $true
}

# Inform if known gitignored local files are present on disk (not a failure, just awareness)
foreach ($priv in @("AgentResearch.md", "DemoTechnical.md", "env-manifest.json", ".env")) {
    if (Test-Path (Join-Path $repoRoot $priv)) {
        Write-Host "[INFO] Local gitignored file present (excluded from scan/publish): $priv" -ForegroundColor DarkGray
    }
}

# 3. Define detection rules (constructed safely so patterns never trigger false positives)
$rules = @(
    @{
        Name    = "Literal_GUID"
        Pattern = '(?i)\b(?!00000000-0000-0000-0000-000000000000\b)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b'
        Message = "Literal GUID detected (use <PLACEHOLDER_GUID> instead)"
    },
    @{
        Name    = "Live_OnMicrosoft_Domain"
        Pattern = '(?i)\b[a-z0-9][a-z0-9-]{1,62}\.onmicrosoft\.com\b'
        Message = "Live Entra *.onmicrosoft.com domain detected (use <TENANT_DOMAIN>)"
    },
    @{
        Name    = "Live_Dataverse_OrgUrl"
        Pattern = '(?i)https://(?!<YOUR_ORG>\b|orgname\b|example-sandbox\b)[a-z0-9-]+\.crm[0-9]*\.dynamics\.com'
        Message = "Live Dataverse org URL detected (use https://<YOUR_ORG>.crm.dynamics.com)"
    },
    @{
        Name    = "CDX_Portal_Link"
        Pattern = '(?i)cdx\.transform\.microsoft\.com'
        Message = "Internal CDX demo portal link detected"
    },
    @{
        Name    = "JWT_Bearer_Token"
        Pattern = 'eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}'
        Message = "Possible JWT / Bearer token detected"
    },
    @{
        Name    = "Storage_Account_Key"
        Pattern = '(?i)AccountKey\s*=\s*[A-Za-z0-9+/=]{12,}'
        Message = "Azure Storage AccountKey detected"
    },
    @{
        Name    = "SAS_Token"
        Pattern = '(?i)(SharedAccessSignature\s+sr=|(\?|&)sig=[A-Za-z0-9%+/=]{20,}|sv=\d{4}-\d{2}-\d{2}[^\s]*sig=)'
        Message = "Shared Access Signature (SAS) token detected"
    },
    @{
        Name    = "Private_Key_Block"
        Pattern = '-----BEGIN\s+(RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE\s+KEY-----'
        Message = "Private key material detected"
    },
    @{
        Name    = "Hardcoded_Secret_Assignment"
        Pattern = '(?i)\b(client_secret|password)\s*[:=]\s*["''](?!<)[^"'']{4,}["'']'
        Message = "Hardcoded credential assignment detected"
    },
    @{
        Name    = "Confidential_Banner"
        Pattern = '(?i)\b(Microsoft\s+Confidential|Customer\s+Confidential|STRICTLY\s+CONFIDENTIAL|Internal\s+Use\s+Only)\b'
        Message = "Confidential/internal classification banner detected"
    },
    @{
        Name    = "Direct_Public_Registry_Config"
        Pattern = '(?i)^\s*(registry|index-url|url)\s*=\s*"?https?://(registry\.npmjs\.org|pypi\.org)'
        Message = "Direct unproxied public registry configured (must use <APPROVED_MICROSOFT_*_PROXY_URL>)"
    }
)

# 4. Load optional local gitignored blocklist terms
$customTerms = New-Object System.Collections.Generic.List[string]
if (Test-Path $BlocklistPath) {
    foreach ($line in (Get-Content -Path $BlocklistPath)) {
        $trimmed = $line.Trim()
        if ($trimmed -and -not $trimmed.StartsWith("#")) {
            $customTerms.Add($trimmed)
        }
    }
    Write-Host ("[INFO] Loaded {0} custom term(s) from local gitignored blocklist." -f $customTerms.Count) -ForegroundColor DarkGray
}

# 5. Scan each publishable file line-by-line
$scannedCount = 0
foreach ($file in $files) {
    $scannedCount++
    $relPath = $file.FullName.Substring($repoRoot.Length).TrimStart('\', '/')
    $lines = Get-Content -Path $file.FullName -ErrorAction SilentlyContinue
    if ($null -eq $lines) { continue }

    $lineNum = 0
    foreach ($line in $lines) {
        $lineNum++
        foreach ($rule in $rules) {
            if ($line -match $rule.Pattern) {
                $findings.Add(("[{0}] {1}:{2} — {3}" -f $rule.Name, $relPath, $lineNum, $rule.Message))
            }
        }
        foreach ($term in $customTerms) {
            if ($line -match [regex]::Escape($term)) {
                $findings.Add(("[LOCAL_BLOCKLIST] {0}:{1} — matched local blocklist term" -f $relPath, $lineNum))
            }
        }
    }
}

Write-Host ("Scanned {0} publishable file(s)." -f $scannedCount) -ForegroundColor Cyan

if ($findings.Count -gt 0) {
    Write-Host ("FAIL: Found {0} sanitization issue(s):" -f $findings.Count) -ForegroundColor Red
    foreach ($f in $findings) {
        Write-Host "  - $f" -ForegroundColor Red
    }
    exit 1
}

Write-Host "PASS: Zero secrets, real GUIDs, tenant domains, customer data, or confidential markers found." -ForegroundColor Green
exit 0
