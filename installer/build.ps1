# Builds the compiled PC edition of MIR MEDIA LABS.
#   powershell -File installer\build.ps1 [-Bump] [-Publish -Notes "what changed"]
#
#   app\MirMediaLabs.exe        the server + launcher, compiled to native code by Nuitka (no .py ships);
#                               the web UI is minified and embedded inside the binary
#   MirMediaLabs-Setup.exe      native one-file setup wizard carrying the app (payload.zip)
#   -Publish                    signs the setup (Ed25519) into updates\pc\ = the PC update server,
#                               served by this PC's MIR MEDIA LABS at /updates/pc/
param([switch]$Bump, [switch]$Publish, [switch]$Public, [string]$Notes = "", [string]$UpdateUrl = "")
# -Public: GitHub release build - no private update URL or channel token inside the binary.
# Update channel: -UpdateUrl, else $env:MML_UPDATE_URL, else installer\signing\update_url.txt (private, gitignored).
# Empty = auto-update off (public builds get updates from GitHub Releases).
if ($Public) { $UpdateUrl = "-" }
if (-not $UpdateUrl) { $UpdateUrl = $env:MML_UPDATE_URL }
$urlFile = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'signing\update_url.txt'
if (-not $UpdateUrl -and (Test-Path $urlFile)) { $UpdateUrl = (Get-Content $urlFile -Raw).Trim() }
$ErrorActionPreference = 'Stop'
$here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$root  = Split-Path -Parent $here
$build = Join-Path $here 'build'
$tools = Join-Path $build 'tools'
$py    = Join-Path $build 'nvenv\Scripts\python.exe'
# a public build must carry the existing release key: fail now, before any download or compile
if ($Public -and -not (Get-ChildItem (Join-Path $here 'signing') -Filter '*.key' -File -ErrorAction SilentlyContinue)) {
    throw 'No release signing key in installer\signing. A public build must use the existing release key (the folder is gitignored, so fresh checkouts and worktrees lack it): copy the key file from the release PC and build again. A public build never generates a new key.'
}
$env:NUITKA_CACHE_DIR = Join-Path $tools 'nuitka-cache'     # real folder (the app sandbox virtualizes AppData)
$env:PYTHONUTF8 = '1'

# 0. build venv: Python 3.12 + Nuitka (MinGW is downloaded by Nuitka on first build)
if (-not (Test-Path $py)) {
    $uv = Join-Path $tools 'uv.exe'
    if (-not (Test-Path $uv)) {
        New-Item -ItemType Directory -Force $tools | Out-Null
        Invoke-WebRequest https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip -OutFile "$tools\uv.zip"
        Expand-Archive "$tools\uv.zip" $tools -Force
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'; $env:UV_CACHE_DIR = Join-Path $tools 'uvcache'
    & $uv venv (Join-Path $build 'nvenv') --python 3.12 --managed-python
    & $uv pip install --python $py nuitka ordered-set zstandard flask requests cryptography qrcode pillow anthropic openai "yt-dlp[default]"
}
# the Downloader / Converter (grab.py) needs yt-dlp inside the binary — older build venvs get it added here
& $py -c "import yt_dlp" 2>$null
if ($LASTEXITCODE) { & (Join-Path $tools 'uv.exe') pip install --python $py "yt-dlp[default]" }
# phase-2 tools: Design's websocket bridge (flask-sock + websockets), Kinetic + Studio stage pixel passes (numpy + OpenCV)
& $py -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('flask_sock', 'websockets', 'numpy', 'cv2')) else 1)"
if ($LASTEXITCODE) { & (Join-Path $tools 'uv.exe') pip install --python $py flask-sock websockets numpy opencv-python-headless }
# Link-free build paths. When the build Python is reached through a junction or symlink (a moved folder, a shared toolchain)
# and a DLL resolves to the real path, Nuitka drops it as an "outside dependency": v1.0.39's setup lost libffi-8.dll
# (ctypes) and aborted at start. Use the real venv path and point pyvenv.cfg's home at the real base Python.
$real = (& $py -c "import os, sys; print(os.path.realpath(sys.prefix) + '|' + os.path.realpath(sys.base_prefix))").Trim()
$venvReal, $baseReal = $real.Split('|')
$cfg = Join-Path $venvReal 'pyvenv.cfg'
$cfgText = @(Get-Content $cfg)
if ($cfgText -notcontains "home = $baseReal") { $cfgText -replace '^home\s*=.*$', "home = $baseReal" | Set-Content -Encoding ascii $cfg }
$py = Join-Path $venvReal 'Scripts\python.exe'
$env:NUITKA_CACHE_DIR = (& $py -c "import os, sys; print(os.path.realpath(sys.argv[1]))" $env:NUITKA_CACHE_DIR).Trim()

function Assert-AllDlls($report, $what) {
    # a DLL Nuitka left out makes the program abort on the import that needs it, so it must fail the build, not the user
    $dropped = @(Select-String -Path $report -Pattern '<excluded_dll [^>]*reason="no outside dependencies' | ForEach-Object { $_.Line.Trim() })
    if ($dropped.Count) { throw "Nuitka ($what) left out $($dropped.Count) DLL(s):`n$($dropped -join "`n")" }
}

function Assert-Modules($report, $names) {
    # an add-on Nuitka didn't compile in is just missing at run time (its panel 404s -> a black screen), so fail here
    $missing = @($names | Where-Object { -not (Select-String -Path $report -Pattern ('<module name="' + $_ + '"') -Quiet) })
    if ($missing.Count) { throw "Nuitka (app) left out lab add-on module(s): $($missing -join ', ')" }
}

if (-not (Test-Path (Join-Path $here 'pc_version.json'))) { '{"version": "1.0.0"}' | Set-Content -Encoding ascii (Join-Path $here 'pc_version.json') }
if ($Bump) { & $py (Join-Path $here 'build_tool.py') bump }
$ver = (Get-Content (Join-Path $here 'pc_version.json') | ConvertFrom-Json).version
"== MIR MEDIA LABS PC v$ver"

# 1. keys + staged source (server code + generated _buildinfo / _assets)
& $py (Join-Path $here 'build_tool.py') keys $(if ($Public) { '--public' })
if ($LASTEXITCODE) { throw 'keys failed' }
$src = Join-Path $build 'src'
& $py (Join-Path $here 'build_tool.py') stage $src $UpdateUrl
if ($LASTEXITCODE) { throw 'stage failed' }

# 2. compile the app (standalone folder, no console)
# short output path: deep SDK modules (anthropic.types.beta...) overflow Windows' 260-char path limit under installer\build
$appOut = if ($env:MML_APPOUT) { $env:MML_APPOUT } else { 'C:\mmb' }
Remove-Item $appOut -Recurse -Force -ErrorAction SilentlyContinue
$ico  = Join-Path $root 'MirMediaLabs.ico'
# plain string arrays: PowerShell 5.1 splits "--opt=(expr)" into two arguments
# MML_NOLTO=1: skip link-time optimisation (the LTO link of ~5500 files needs 15+ GB free RAM and ~1.5 h)
$lto = if ($env:MML_NOLTO) { "--lto=no" } else { "--lto=yes" }
$common = @("-m", "nuitka", "--low-memory", "--nofollow-import-to=yt_dlp.extractor.lazy_extractors", "--assume-yes-for-downloads", "--windows-console-mode=disable", "--python-flag=no_docstrings", "--python-flag=no_asserts", $lto, "--deployment",
            "--windows-icon-from-ico=$ico", "--company-name=MirCorp", "--product-name=MIR MEDIA LABS",
            "--file-version=$ver.0", "--product-version=$ver.0", "--copyright=(c) 2026 MirCorp. GPL-3.0")
$appArgs = $common + @("--standalone", "--include-package=openai", "--include-package=anthropic", "--include-package=yt_dlp", "--nofollow-import-to=imageio_ffmpeg", "--nofollow-import-to=tkinter", "--include-package=PIL", "--include-package=flask_sock", "--include-package=simple_websocket", "--include-package=websockets",
                       "--output-filename=MirMediaLabs.exe", "--file-description=MIR MEDIA LABS",
                       "--output-dir=$appOut", "--report=$appOut\report.xml", (Join-Path $src 'app_main.py'))
& $py @appArgs
if ($LASTEXITCODE) { throw 'Nuitka (app) failed' }
Assert-AllDlls "$appOut\report.xml" 'app'
Assert-Modules "$appOut\report.xml" @('PIL.Image', 'engine_nodes', 'kinetic', 'motion_wizard', 'motion_library', 'remotion', 'freefield', 'copycat', 'design', 'characters', 'series_assets')
$dist = Join-Path $appOut 'app_main.dist'

# 3. payload = compiled app + Android update folder + icon (never data\, never source)
$stage = Join-Path $build 'payload'
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force (Join-Path $stage 'updates') | Out-Null
Copy-Item $dist (Join-Path $stage 'app') -Recurse
# flask watermark logo next to the compiled watermark module (watermark.MARK = <app>\mark.png)
Copy-Item (Join-Path $root 'server\mark.png') (Join-Path $stage 'app\mark.png')
# ALTER kit (MIT scripts run by alter.py with the engine's Python) next to the compiled alter module
Copy-Item (Join-Path $root 'server\alter_kit') (Join-Path $stage 'app\alter_kit') -Recurse
# CAST identity helper: a plain script run by the optional InsightFace Python (never imported by the app)
Copy-Item (Join-Path $root 'server\char_faceid.py') (Join-Path $stage 'app\char_faceid.py')
# MIR MOTION engine source (Remotion daemon + scenes + prebuilt player/schema); the wizard installs Node + npm ci
$mo = Join-Path $stage 'motion'
New-Item -ItemType Directory -Force $mo | Out-Null
foreach ($f in 'server.mjs', 'build_player.mjs', 'package.json', 'package-lock.json', 'tsconfig.json') { Copy-Item (Join-Path $root "motion\$f") $mo }
foreach ($d in 'src', 'dist', 'public', 'mg_assets') { if (Test-Path (Join-Path $root "motion\$d")) { Copy-Item (Join-Path $root "motion\$d") (Join-Path $mo $d) -Recurse } }
# generated at setup (node mg_assets/build_vectors.mjs) or per user — never shipped
foreach ($d in 'public\mg\vec', 'public\mg\art', 'public\episodes', 'public\mg\_raw') { Remove-Item (Join-Path $mo $d) -Recurse -Force -ErrorAction SilentlyContinue }
# phase-2 engines that ship with the lab: MIR KINETIC (Apache-2.0 FX + OFL fonts), the OpenField Studio pack (MIT),
# and the CopyCat overlay that Setup lays over the Openjutsu (MIT) download
Copy-Item (Join-Path $root 'kinetic') (Join-Path $stage 'kinetic') -Recurse
Copy-Item (Join-Path $root 'server\studio_packs') (Join-Path $stage 'studio_packs') -Recurse
Copy-Item (Join-Path $here 'copycat') (Join-Path $stage 'copycat_overlay') -Recurse
if ($Public) {
    # public payload carries the MirCorp-signed release APK (never the private debug build)
    $rel = Join-Path $root 'MirMediaLabs-release.apk'
    if (-not (Test-Path $rel)) { throw 'run build_apk.ps1 -Release first' }
    Copy-Item $rel "$stage\updates\MirMediaLabs.apk"
    $g = Get-Content (Join-Path $root 'app\app\build.gradle') -Raw
    $vj = [ordered]@{ versionCode = [int]([regex]::Match($g, 'versionCode (\d+)').Groups[1].Value);
                      versionName = [regex]::Match($g, 'versionName "([^"]+)"').Groups[1].Value; notes = "";
                      apk = "MirMediaLabs.apk"; sha256 = (Get-FileHash $rel -Algorithm SHA256).Hash.ToLower() } | ConvertTo-Json
    [IO.File]::WriteAllText("$stage\updates\version.json", $vj)
} else {
    foreach ($f in 'version.json', 'MirMediaLabs.apk') { if (Test-Path "$root\updates\$f") { Copy-Item "$root\updates\$f" "$stage\updates" } }
}
Copy-Item (Join-Path $root 'MirMediaLabs.ico') $stage
$zip = Join-Path $build 'payload.zip'
Remove-Item $zip -ErrorAction SilentlyContinue
& $py -c "import shutil,sys; shutil.make_archive(sys.argv[1][:-4], 'zip', sys.argv[2])" $zip $stage
"{`"version`": `"$ver`"}" | Set-Content -Encoding ascii (Join-Path $build 'build.json')
if (-not (Test-Path (Join-Path $build 'icon-64.png'))) { Copy-Item (Join-Path $root 'server\static\icon-512.png') (Join-Path $build 'icon-64.png') }

# 3b. showcase gallery (real MML renders) + mobile-companion QR for the wizard — Pillow runs here, not in the setup
& $py -c "import PIL, qrcode" 2>$null
if ($LASTEXITCODE) { & (Join-Path $tools 'uv.exe') pip install --python $py pillow qrcode }
$show = Join-Path $build 'showcase'
& $py (Join-Path $here 'make_showcase.py') $show
if ($LASTEXITCODE) { throw 'showcase failed' }

# 4. compile the setup wizard (one file)
$setupOut = Join-Path $build 'setupout'
$setupArgs = $common + @("--onefile", "--enable-plugin=tk-inter", "--include-package=certifi",
    "--include-data-files=$zip=payload.zip", "--include-data-files=$build\build.json=build.json",
    "--include-data-files=$ico=MirMediaLabs.ico", "--include-data-files=$build\icon-64.png=icon-64.png",
    "--include-data-dir=$show=showcase",
    "--output-filename=MirMediaLabs-Setup.exe", "--file-description=MIR MEDIA LABS Setup",
    "--output-dir=$setupOut", "--report=$setupOut\report.xml", (Join-Path $here 'setup_wizard.py'))
& $py @setupArgs
if ($LASTEXITCODE) { throw 'Nuitka (setup) failed' }
Assert-AllDlls "$setupOut\report.xml" 'setup'
$exe = Join-Path $setupOut 'MirMediaLabs-Setup.exe'
# smoke test: the real exe unpacks, imports everything and opens (then closes) a Tk window; a crash fails the build
$st = Start-Process $exe -ArgumentList '--selftest' -PassThru
if (-not $st.WaitForExit(180000)) { $st | Stop-Process -Force; throw 'setup self-test timed out' }
if ($st.ExitCode -ne 0) { throw ('setup self-test failed (exit 0x{0:X})' -f $st.ExitCode) }
'setup self-test passed'
Copy-Item $exe (Join-Path $root 'MirMediaLabs-Setup.exe') -Force
"built MirMediaLabs-Setup.exe v$ver ($([math]::Round((Get-Item $exe).Length/1MB,1)) MB)"

# 5. publish to the update server
if ($Publish) {
    $t0 = Get-Date
    & $py (Join-Path $here 'build_tool.py') publish $exe $Notes
    if ($LASTEXITCODE) { throw 'publish failed' }
    if (-not (Get-ChildItem (Join-Path $root 'updates\pc') -File | Where-Object { $_.LastWriteTime -ge $t0.AddSeconds(-5) })) { throw 'publish wrote nothing to updates\pc' }
    "PUBLISH OK v$ver"
}
