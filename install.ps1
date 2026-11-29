# Install agent-sync on Windows 10 or 11. In PowerShell:
#
#   irm https://raw.githubusercontent.com/Kasakir-AI/agent-sync/main/install.ps1 | iex
#
# It installs git with winget when it is missing, uv with its own installer when it is missing, and agent-sync from
# PyPI, where it is kasakir-agent-sync, with `uv tool install` (uv finds a Python 3.11 or later, or brings its own).
# Then it runs `agent-sync setup`, which finds your agents and installs Node and the agent CLIs you choose. Run it
# again to reinstall; agent-sync then updates itself.
#
# AGENT_SYNC_SOURCE installs from another place (a checkout's folder, or git+https://github.com/Kasakir-AI/agent-sync.git
# for the newest commit), and AGENT_SYNC_NO_SETUP=1 skips `agent-sync setup`.

$ErrorActionPreference = 'Stop'
$source = 'kasakir-agent-sync'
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
# A .old that still runs can't be deleted, so each one set aside takes the next free number.
$bin = (& uv tool dir --bin).Trim()
$aside = @{}
foreach ($name in 'agent-sync.exe', 'agent-sync-statusline.exe') {
    $program = Join-Path $bin $name
    Get-ChildItem -Path $bin -Filter "$name.old*" -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    if (Test-Path $program) {
        $number = 1
        while (Test-Path "$program.old.$number") { $number++ }
        Move-Item $program "$program.old.$number" -ErrorAction SilentlyContinue
        if (-not (Test-Path $program)) { $aside[$program] = "$program.old.$number" }
    }
}
# --upgrade, never --force: since uv 0.10.10 --force rebuilds the tool's folder, which fails on the running
# Python and leaves the folder without agent-sync. No --python either: another Python than the installed copy's
# makes uv rebuild the folder too. uv picks one that agent-sync accepts (3.11 or later), or downloads one.
& uv tool install --upgrade $source
$failed = $LASTEXITCODE
foreach ($program in $aside.Keys) {
    # a program uv didn't write (it failed, or had nothing to do) goes back; one still running stays aside until
    # the next install or update removes it
    if (-not (Test-Path $program)) { Move-Item $aside[$program] $program }
    else { Remove-Item $aside[$program] -Force -ErrorAction SilentlyContinue }
}
if ($failed) {
    throw ("uv could not install agent-sync from $source (exit $failed). If a program still runs it " +
           '(Claude Code runs its status line), close that and run this again.')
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
