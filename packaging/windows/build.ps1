param([Parameter(Mandatory=$true)][string]$OutputDir, [switch]$WorkingTreeAssets)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$OutputDir = [System.IO.Path]::GetFullPath($OutputDir)
if (Test-Path -LiteralPath $OutputDir) { throw "Choose a new output directory: $OutputDir" }
$seed = Join-Path $OutputDir 'asset-input'
New-Item -ItemType Directory -Path $seed | Out-Null
New-Item -ItemType Directory -Path (Join-Path $OutputDir 'spec') | Out-Null
$archive = Join-Path $OutputDir 'assets.tar'
Push-Location $repo
try {
    python -c "import platform, struct, sys; assert sys.platform == 'win32' and platform.machine().upper() in {'AMD64', 'X86_64'} and struct.calcsize('P') == 8"
    if ($LASTEXITCODE -ne 0) { throw 'A Windows x64 Python is required.' }
    git archive --format=tar --output=$archive HEAD frontend data worldbook worldbook_generated game_engine/strategy_examples game_engine/main_engine.py game_engine/state_manager.py game_engine/card_flow.py game_engine/skill_dsl.py game_engine/skill_runtime_core.py game_engine/skill_runtime_state.py game_engine/skill_manager.py game_engine/skills_wei.py game_engine/skills_qun.py game_engine/skills_wu.py
    if ($LASTEXITCODE -ne 0) { throw 'Could not stage bundled assets.' }
    tar -xf $archive -C $seed
    if ($LASTEXITCODE -ne 0) { throw 'Could not unpack bundled assets.' }
    if ($WorkingTreeAssets) {
        # Only overlay tracked, changed files already present in the staged asset tree.
        $changed = git diff HEAD --name-only -- frontend game_engine
        if ($LASTEXITCODE -ne 0) { throw 'Could not list changed assets.' }
        foreach ($relative in $changed) {
            $staged = Join-Path $seed $relative
            $working = Join-Path $repo $relative
            if ((Test-Path -LiteralPath $staged -PathType Leaf) -and (Test-Path -LiteralPath $working -PathType Leaf)) {
                Copy-Item -LiteralPath $working -Destination $staged -Force
            }
        }
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../android/app/src/main/launcher-icon-source.png') -Destination (Join-Path $seed 'frontend/assets/favicon.png') -Force

    $flags = @('--icon', (Join-Path $PSScriptRoot 'SanguoshaTavern.ico'), '--noconfirm', '--clean', '--onedir', '--console', '--noupx', '--name', 'SanguoshaTavern', '--paths', $repo,
        '--distpath', (Join-Path $OutputDir 'dist'), '--workpath', (Join-Path $OutputDir 'work'), '--specpath', (Join-Path $OutputDir 'spec'),
        '--collect-submodules', 'websockets', '--hidden-import', 'game_engine.skills_shu', '--hidden-import', 'game_engine.skills_wei',
        '--hidden-import', 'game_engine.skills_wu', '--hidden-import', 'game_engine.skills_qun')
    foreach ($folder in @('frontend', 'data', 'worldbook', 'worldbook_generated', 'game_engine')) {
        # PyInstaller 在 Windows 上用 ';' 分隔 --add-data 的源与目标目录。
        $flags += @('--add-data', "${seed}/${folder};$folder")
    }
    python -m PyInstaller @flags (Join-Path $PSScriptRoot 'launcher.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
    $app = Join-Path $OutputDir 'dist/SanguoshaTavern'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.txt') -Destination $app
    $zip = Join-Path $OutputDir 'SanguoshaTavern-win-x64.zip'
    Compress-Archive -LiteralPath $app -DestinationPath $zip
    $sum = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    Set-Content -LiteralPath "$zip.sha256" -Value "$sum  SanguoshaTavern-win-x64.zip" -Encoding ascii
} finally { Pop-Location }
