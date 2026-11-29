# Install agent-sync on Windows 10 or 11. In PowerShell:
#
#   irm https://raw.githubusercontent.com/Kasakir-AI/agent-sync/main/install.ps1 | iex
#
# It installs git with winget when it is missing, uv with its own installer when it is missing, and agent-sync with
# `uv tool install` (uv finds a Python 3.11 or later, or brings its own). Then it runs `agent-sync setup`, which finds your agents and
# installs Node and the agent CLIs you choose. Run it again to reinstall; agent-sync then updates itself.
#
# AGENT_SYNC_SOURCE installs from another place (a checkout's folder, for example), and AGENT_SYNC_NO_SETUP=1 skips
# `agent-sync setup`.

$ErrorActionPreference = 'Stop'
$source = 'git+https://github.com/Kasakir-AI/agent-sync.git'
if ($env:AGENT_SYNC_SOURCE) { $source = $env:AGENT_SYNC_SOURCE }

function Test-Program([string]$Name) {
    [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Update-SessionPath {
    # Installers add their folders to your PATH for new windows; this window gets them too.
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'Machine')
}

if (-not (Test-Program 'git')) {
    if (-not (Test-Program 'winget')) {
        throw 'agent-sync needs git. Install Git for Windows from https://git-scm.com/install/windows, then run this again.'
    }
    Write-Host '== git (winget)'
    winget install --id Git.Git --exact --source winget --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE) { throw "winget could not install git (exit $LASTEXITCODE)." }
    Update-SessionPath
}

if (-not (Test-Program 'uv')) {
    Write-Host '== uv'
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    Update-SessionPath
}

Write-Host '== agent-sync'
# Windows won't overwrite a running program (a status line Claude Code is running, or a scheduled run), but it lets
# one be renamed: set the old ones aside, as agent-sync does when it updates itself.
$bin = (& uv tool dir --bin).Trim()
foreach ($name in 'agent-sync.exe', 'agent-sync-statusline.exe') {
    $program = Join-Path $bin $name
    Remove-Item "$program.old" -Force -ErrorAction SilentlyContinue
    if (Test-Path $program) { Move-Item $program "$program.old" -Force -ErrorAction SilentlyContinue }
}
# No --python: asking for another Python than the installed copy has makes uv rebuild its folder, which fails while
# a program from it runs. uv picks one that agent-sync accepts (3.11 or later), or downloads one.
& uv tool install --force $source
if ($LASTEXITCODE) {
    foreach ($name in 'agent-sync.exe', 'agent-sync-statusline.exe') {
        $program = Join-Path $bin $name
        if (-not (Test-Path $program) -and (Test-Path "$program.old")) { Move-Item "$program.old" $program }
    }
    throw ("uv could not install agent-sync from $source (exit $LASTEXITCODE). If a program still runs it " +
           '(Claude Code runs its status line), close that and run this again.')
}
foreach ($name in 'agent-sync.exe', 'agent-sync-statusline.exe') {
    # one still running stays until the next install or update removes it
    Remove-Item (Join-Path $bin "$name.old") -Force -ErrorAction SilentlyContinue
}
& uv tool update-shell | Out-Null     # puts uv's program folder on your PATH, for new windows
Update-SessionPath
if (-not (Test-Program 'agent-sync')) { $env:Path = "$bin;$env:Path" }
& agent-sync --version

if ($env:AGENT_SYNC_NO_SETUP -ne '1') {
    Write-Host '== agent-sync setup'
    & agent-sync setup
}

Write-Host @'

Next:
  agent-sync run --dry-run     see what the first run would change
  agent-sync run --force       the first run, every step on screen
  agent-sync install           run it hourly and at login with Task Scheduler
'@
