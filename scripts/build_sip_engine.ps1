param(
    [Parameter(Mandatory)] [string] $BaresipSource,
    [Parameter(Mandatory)] [string] $LibreSource,
    [Parameter(Mandatory)] [string] $BuildDirectory,
    [Parameter(Mandatory)] [string] $OutputDirectory,
    [string] $Cmake = 'cmake',
    [string] $Ninja = 'ninja',
    [string] $Clang = 'clang',
    [string] $ClangCxx = 'clang++'
)

$ErrorActionPreference = 'Stop'
$BaresipSource = (Resolve-Path -LiteralPath $BaresipSource).Path
$LibreSource = (Resolve-Path -LiteralPath $LibreSource).Path
$BuildDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDirectory)
$OutputDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$prefix = Join-Path $BuildDirectory 'prefix'
$libreBuild = Join-Path $BuildDirectory 'libre'
$baresipBuild = Join-Path $BuildDirectory 'baresip'

function Invoke-Checked($Program, $Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with code $LASTEXITCODE" }
}

$patch = Join-Path $PSScriptRoot 'baresip-local-control.patch'
& git -C $BaresipSource apply --reverse --check $patch 2>$null
if ($LASTEXITCODE -ne 0) {
    Invoke-Checked git @('-C', $BaresipSource, 'apply', $patch)
}

$cmakeArgs = @(
    '-G', 'Ninja', "-DCMAKE_MAKE_PROGRAM=$Ninja", "-DCMAKE_C_COMPILER=$Clang",
    "-DCMAKE_CXX_COMPILER=$ClangCxx", '-DCMAKE_BUILD_TYPE=Release', '-DUSE_UNIXSOCK=OFF',
    '-DCMAKE_DISABLE_FIND_PACKAGE_OpenSSL=ON', '-DCMAKE_DISABLE_FIND_PACKAGE_ZLIB=ON'
)
Invoke-Checked $Cmake (@('-S', $LibreSource, '-B', $libreBuild,
    "-DCMAKE_INSTALL_PREFIX=$prefix", '-DLIBRE_BUILD_SHARED=OFF') + $cmakeArgs)
Invoke-Checked $Cmake @('--build', $libreBuild, '--target', 'install')
Invoke-Checked $Cmake (@('-S', $BaresipSource, '-B', $baresipBuild,
    "-DCMAKE_PREFIX_PATH=$prefix", "-DRE_INCLUDE_DIR=$prefix/include/re",
    '-DSTATIC=ON', '-DCMAKE_EXE_LINKER_FLAGS=-static',
    '-DMODULES=account;aubridge;auconv;auresamp;ctrl_tcp;echo;g711;menu;wasapi') + $cmakeArgs)
Invoke-Checked $Cmake @('--build', $baresipBuild, '--target', 'baresip_exe')

$sounds = Join-Path $OutputDirectory 'sounds'
New-Item -ItemType Directory -Path $sounds -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $baresipBuild 'baresip.exe') -Destination $OutputDirectory
Copy-Item -LiteralPath (Join-Path $BaresipSource 'LICENSE') -Destination (Join-Path $OutputDirectory 'LICENSE-baresip.txt')
Copy-Item -LiteralPath (Join-Path $LibreSource 'LICENSE') -Destination (Join-Path $OutputDirectory 'LICENSE-libre.txt')
Get-ChildItem -LiteralPath (Join-Path $BaresipSource 'share') -Filter '*.wav' |
    Copy-Item -Destination $sounds
