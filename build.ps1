param(
    [switch]$SkipDeps,
    [switch]$RecreateVenv,
    [string]$PythonVersion = '3.13'
)
$ErrorActionPreference = 'Stop'
$voiceProject = $PSScriptRoot
$voiceVenv = Join-Path $voiceProject '.venv'
$voicePython = Join-Path $voiceVenv 'Scripts\python.exe'

function Test-VoicePython {
    param([string]$Python)
    if (-not (Test-Path -LiteralPath $Python)) { return $false }
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Python -c "import sys" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $previous
    }
}

function Test-PyLauncherVersion {
    param([string]$Version)
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if (-not $launcher) { return $false }
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = & py -0p 2>&1
        if ($LASTEXITCODE -ne 0) { return $false }
        foreach ($line in $lines) {
            if ("$line" -match [regex]::Escape("-V:$Version")) { return $true }
        }
        return $false
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $previous
    }
}

if ($RecreateVenv -and (Test-Path -LiteralPath $voiceVenv)) {
    Write-Host 'Removing existing .venv (RecreateVenv)...'
    Remove-Item -LiteralPath $voiceVenv -Recurse -Force
}

if ((Test-Path -LiteralPath $voicePython) -and -not (Test-VoicePython -Python $voicePython)) {
    Write-Warning 'Existing .venv is broken or was copied from another computer. Recreating it...'
    Remove-Item -LiteralPath $voiceVenv -Recurse -Force
}

if (-not (Test-Path -LiteralPath $voicePython)) {
    $voiceCreated = $false

    # 1) Windows Python launcher with the requested version (default 3.13).
    if (Test-PyLauncherVersion -Version $PythonVersion) {
        Write-Host "Creating .venv with py -$PythonVersion..."
        $ErrorActionPreference = 'Continue'
        & py "-$PythonVersion" -m venv $voiceVenv
        $venvCode = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($venvCode -eq 0 -and (Test-Path -LiteralPath $voicePython)) { $voiceCreated = $true }
    }

    # 2) uv can provision and manage the required Python automatically.
    if (-not $voiceCreated) {
        $voiceUv = Get-Command uv -ErrorAction SilentlyContinue
        if ($voiceUv) {
            Write-Host "Provisioning Python $PythonVersion with uv..."
            $ErrorActionPreference = 'Continue'
            & uv python install $PythonVersion
            $uvCode = $LASTEXITCODE
            if ($uvCode -eq 0) {
                & uv venv --python $PythonVersion --seed $voiceVenv
                $uvCode = $LASTEXITCODE
            }
            $ErrorActionPreference = 'Stop'
            if ($uvCode -eq 0 -and (Test-Path -LiteralPath $voicePython)) { $voiceCreated = $true }
        }
    }

    # 3) Fallback: the python command available in PATH.
    if (-not $voiceCreated) {
        $voiceSystemPython = Get-Command python -ErrorAction SilentlyContinue
        if ($voiceSystemPython) {
            Write-Host 'Creating .venv with python from PATH...'
            $ErrorActionPreference = 'Continue'
            & python -m venv $voiceVenv
            $venvCode = $LASTEXITCODE
            $ErrorActionPreference = 'Stop'
            if ($venvCode -eq 0 -and (Test-Path -LiteralPath $voicePython)) { $voiceCreated = $true }
        }
    }

    if (-not $voiceCreated -or -not (Test-VoicePython -Python $voicePython)) {
        throw "Could not create .venv. Install Python $PythonVersion (for example: uv python install $PythonVersion) and run build.ps1 again."
    }
}

if (-not $SkipDeps) {
    $ErrorActionPreference = 'Continue'
    & $voicePython -m pip --version *> $null
    $pipCode = $LASTEXITCODE
    if ($pipCode -ne 0) {
        & $voicePython -m ensurepip --upgrade | Out-Null
        $pipCode = $LASTEXITCODE
    }
    if ($pipCode -eq 0) {
        Write-Host 'Installing dependencies from requirements-dev.txt...'
        & $voicePython -m pip install --disable-pip-version-check -r (Join-Path $voiceProject 'requirements-dev.txt')
        $pipCode = $LASTEXITCODE
    }
    $ErrorActionPreference = 'Stop'
    if ($pipCode -ne 0) { throw 'Dependency installation failed' }
}

$voicePreviousPath = $env:PATH
try {
    $ErrorActionPreference = 'Continue'
    $voiceBasePython = & $voicePython -c 'import sys; print(sys.base_prefix)'
    $pythonCode = $LASTEXITCODE
    if ($pythonCode -ne 0 -or -not $voiceBasePython) { throw 'Could not query the base Python of .venv' }
    $voiceBasePython = "$voiceBasePython".Trim()
    # Prevent unrelated tools in PATH from supplying incompatible DLLs.
    $voiceSystemRoot = $env:SystemRoot
    $env:PATH = "$(Join-Path $voiceVenv 'Scripts');$voiceBasePython;$voiceSystemRoot\System32;$voiceSystemRoot;$voiceSystemRoot\System32\Wbem"
    Write-Host 'Building VoiceStudio.exe with PyInstaller...'
    & $voicePython -m PyInstaller (Join-Path $voiceProject 'VoiceStudio.spec') --distpath $voiceProject --workpath (Join-Path $voiceProject 'build') --noconfirm --clean
    $buildCode = $LASTEXITCODE
} finally {
    $env:PATH = $voicePreviousPath
    $ErrorActionPreference = 'Stop'
}
if ($buildCode -ne 0) { throw 'Build failed' }
$voiceExe = Join-Path $voiceProject 'App\VoiceStudio.exe'
if (-not (Test-Path -LiteralPath $voiceExe)) { throw "Build finished but $voiceExe was not found" }
Write-Host "Ready: $voiceExe"
