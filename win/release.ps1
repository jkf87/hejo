# 해조 윈도우 배포판 만들기 (PowerShell 5.1). 규격: PACKAGE_CONTRACT.md.
#   powershell -NoProfile -ExecutionPolicy Bypass -File win\release.ps1 -Repo <저장소> [-Work C:\osdbuild] [-Dotnet <dotnet.exe>] [-Iscc <ISCC.exe>] [-NoDownload] [-Extra <말 목록>]
# 만드는 것: <Work>\out\hejo-<판>-setup.exe, hejo-<판>-setuptest-setup.exe (판은 hejo.iss 의 AppVer), SHA256SUMS.txt
# 받는 것은 win\installer\downloads.json 에 적힌 38개(파이썬 1, NuGet 런타임 팩 2, 휠 35)뿐이고, 받은 뒤 크기·해시를 맞춰 본다(WIN_DOWNLOADS.md).
# 받아쓰기 모델(nano)은 받지 않는다. 빌드 기기의 -Models 폴더(기본 C:\osdbuild\models\nano-ko)에 미리 둔 것을 win\installer\nano.json 의 크기·해시로 맞춰 넣는다.
# Inno Setup 은 받지 않는다(깔려 있어야 한다). dotnet publish 는 <Work>\dl\nupkg 하나만 출처로 쓴다(NuGet.Config 에 <clear />).
# 작업 폴더에는 계정 이름이 들어가지 않게 C:\osdbuild 를 기본으로 쓴다. 빌드 경로가 결과물에 남지 않게 한다.
param(
    [Parameter(Mandatory = $true)][string]$Repo,
    [string]$Work = "C:\osdbuild",
    [string]$Dotnet = "E:\openskydive-win\dotnet\dotnet.exe",
    [string]$Iscc = "",
    [string]$Models = "C:\osdbuild\models\nano-ko",
    [switch]$NoDownload,
    [switch]$NoSetupTest,   # 정식판만 굽는다(시험 설치판 생략)
    [string]$Extra = ""
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Repo = (Resolve-Path $Repo).Path
$Dl = Join-Path $Work "dl"; $Wheels = Join-Path $Dl "wheels"; $Stage = Join-Path $Work "stage\hejo"; $Out = Join-Path $Work "out"
New-Item -ItemType Directory -Force -Path $Dl, $Wheels, $Out, "$Work\tmp" | Out-Null
$man = Get-Content (Join-Path $Repo "win\installer\downloads.json") -Raw -Encoding UTF8 | ConvertFrom-Json

function Step($s) { Write-Host ("== " + $s) }

# 받은 파일을 크기·해시로 확인한다. 없거나 다르면(받기 허락이 있을 때만) 받는다. 받은 뒤 다르면 지우고 멈춘다.
function Test-Hash($path, $size, $sha256, $sha512b64) {
    if (-not (Test-Path $path) -or (Get-Item $path).Length -ne $size) { return $false }
    if ($sha256) { return (Get-FileHash $path -Algorithm SHA256).Hash.ToLower() -eq $sha256 }
    $h = (Get-FileHash $path -Algorithm SHA512).Hash
    $bytes = [byte[]]::new($h.Length / 2); for ($i = 0; $i -lt $bytes.Length; $i++) { $bytes[$i] = [Convert]::ToByte($h.Substring($i * 2, 2), 16) }
    return [Convert]::ToBase64String($bytes) -eq $sha512b64
}
function Get-Checked($url, $path, $size, $sha256, $sha512b64 = $null) {
    if (Test-Hash $path $size $sha256 $sha512b64) { return }
    if ($NoDownload) { throw "없거나 맞지 않음: $path" }
    $part = "$path.part"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $part
    if (-not (Test-Hash $part $size $sha256 $sha512b64)) { $got = (Get-Item $part).Length; Remove-Item $part -Force; throw "크기나 해시가 다름: $url ($got)" }
    Move-Item $part $path -Force
}

Step "받기·확인"
$py = $man.python
$pyTar = Join-Path $Dl $py.name
Get-Checked $py.url $pyTar $py.size $py.sha256
$Nupkg = Join-Path $Dl "nupkg"; New-Item -ItemType Directory -Force -Path $Nupkg | Out-Null
foreach ($n in $man.nuget) { Get-Checked $n.url (Join-Path $Nupkg $n.name) $n.size $null $n.sha512_b64 }
foreach ($w in $man.wheels) { Get-Checked $w.url (Join-Path $Wheels $w.file) $w.size $w.sha256 }
# 받는 폴더에는 목록에 있는 것만 있어야 한다
$want = @($py.name) + @($man.nuget | ForEach-Object { "nupkg\" + $_.name }) + @($man.wheels | ForEach-Object { "wheels\" + $_.file })
$have = @(Get-ChildItem $Dl -Recurse -File | ForEach-Object { $_.FullName.Substring($Dl.Length + 1) })
$extraFiles = @($have | Where-Object { $want -notcontains $_ })
if ($extraFiles.Count -gt 0) { throw ("받는 폴더에 목록 밖 파일: " + ($extraFiles -join ", ")) }
Write-Host ("받은 파일 {0}개, {1:N1} MB, 목록 밖 0개" -f $have.Count, ((Get-ChildItem $Dl -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
# 받아쓰기 모델: 받지 않고, 미리 올려 둔 것을 크기·해시로 맞춰 본다
$nano = Get-Content (Join-Path $Repo "win\installer\nano.json") -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($f in $nano.files) {
    if (-not (Test-Hash (Join-Path $Models $f.file) $f.size $f.sha256 $null)) { throw "받아쓰기 모델 파일이 없거나 해시가 다름: $(Join-Path $Models $f.file)" }
}
Write-Host ("받아쓰기 모델 {0}개 해시 맞음" -f @($nano.files).Count)
if (-not $Iscc) {
    foreach ($c in @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe")) { if (Test-Path $c) { $Iscc = $c; break } }
}
if (-not $Iscc -or -not (Test-Path $Iscc)) { throw "ISCC.exe 를 찾지 못함(Inno Setup 6 은 받지 않는다. 깔린 것을 -Iscc 로 준다)" }

Step "묶음 폴더 비우기"
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

Step "앱 빌드(.NET 8, 자체 포함, 받은 런타임 팩만)"
$env:DOTNET_CLI_HOME = "$Work\dotnethome"; $env:NUGET_PACKAGES = "$Work\nuget"; $env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:DOTNET_NOLOGO = "1"; $env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"; $env:TEMP = "$Work\tmp"; $env:TMP = "$Work\tmp"
$env:DOTNET_CLI_UI_LANGUAGE = "en"; $env:DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE = "1"; $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = "false"
# 출처는 받은 폴더 하나. 사용자·기기 NuGet.Config 의 출처는 <clear /> 로 지운다.
$cfg = Join-Path $Work "NuGet.Config"
[IO.File]::WriteAllText($cfg, @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <clear />
    <add key="osd-local" value="$Nupkg" />
  </packageSources>
  <fallbackPackageFolders>
    <clear />
  </fallbackPackageFolders>
</configuration>
"@)
$pubArgs = @((Join-Path $Repo "win\app\OsdWin.csproj"), "-c", "Release", "-r", "win-x64", "--self-contained", "true", "-o", $Stage,
    "-p:RestoreConfigFile=$cfg", "-p:RuntimeFrameworkVersion=8.0.34", "-p:DisableTransitiveFrameworkReferenceDownloads=true", "-p:NuGetAudit=false",
    "-p:DebugType=none", "-p:DebugSymbols=false", "-p:Deterministic=true", "-p:ContinuousIntegrationBuild=true",
    "-p:PathMap=$Repo=src", "-p:GenerateDocumentationFile=false", "-nologo", "-v", "q")
& $Dotnet publish @pubArgs
if ($LASTEXITCODE -ne 0) { throw "dotnet publish 실패" }
$pk = @(Get-ChildItem "$Work\nuget" -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
Write-Host ("NuGet 꾸러미 폴더: " + ($pk -join ", "))
$okPk = @("microsoft.netcore.app.runtime.win-x64", "microsoft.windowsdesktop.app.runtime.win-x64")
if (@($pk | Where-Object { $okPk -notcontains $_ }).Count -gt 0) { throw "받은 런타임 팩 말고 다른 꾸러미가 생김" }

Step "파이썬 풀기"
& "$env:SystemRoot\System32\tar.exe" -xzf $pyTar -C $Stage
if (-not (Test-Path "$Stage\python\python.exe")) { throw "python\python.exe 없음" }
$P = "$Stage\python\python.exe"
$env:PYTHONNOUSERSITE = "1"; $env:PIP_NO_CACHE_DIR = "1"; $env:PIP_CONFIG_FILE = "NUL"; $env:PYTHONDONTWRITEBYTECODE = "1"
& $P -s -c "import pip" 2>$null
if ($LASTEXITCODE -ne 0) { & $P -s -m ensurepip --default-pip | Out-Null }

Step "꾸러미 깔기(받아 둔 휠만, 해시 확인)"
& $P -s -m pip install --no-index --no-deps --require-hashes --find-links $Wheels --no-compile --disable-pip-version-check `
    --no-warn-script-location -r (Join-Path $Repo "win\installer\requirements-win.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install 실패" }

Step "브레인·음성·모델 목록 넣기"
robocopy (Join-Path $Repo "brain\src\hejo") "$Stage\brain\hejo" /E /XD __pycache__ /NFL /NDL /NJH /NJS | Out-Null
robocopy (Join-Path $Repo "voice\win") "$Stage\voice\win" /E /XD __pycache__ tests /NFL /NDL /NJH /NJS | Out-Null
# voice\win\hejo_voice_win.py 가 위 폴더의 hejo_voice(오류 꼴·WAV 검사)를 불러온다
Copy-Item (Join-Path $Repo "voice\hejo_voice.py") "$Stage\voice\hejo_voice.py"
Copy-Item (Join-Path $Repo "mac\Resources\models.json") "$Stage\models.json"
New-Item -ItemType Directory -Force -Path "$Stage\voice\nano" | Out-Null
foreach ($f in $nano.files) { Copy-Item (Join-Path $Models $f.file) "$Stage\voice\nano\$($f.file)" }
foreach ($file in @("hejo-win.exe", "brain\hejo\cli.py", "voice\hejo_voice.py", "voice\win\hejo_voice_win.py")) {
    if (-not (Test-Path -LiteralPath "$Stage\$file" -PathType Leaf)) { throw "묶음 파일 누락: $file" }
}

Step "필요 없는 것 지우기"
$site = "$Stage\python\Lib\site-packages"
$drop = @("$Stage\python\Lib\test", "$Stage\python\Lib\idlelib", "$Stage\python\Lib\tkinter", "$Stage\python\Lib\turtledemo",
          "$Stage\python\Lib\ensurepip", "$Stage\python\tcl", "$Stage\python\Scripts", "$Stage\python\include")
$drop += @(Get-ChildItem $site -Directory | Where-Object { $_.Name -like "pip" -or $_.Name -like "pip-*" } | ForEach-Object { $_.FullName })
foreach ($d in $drop) { if (Test-Path $d) { Remove-Item $d -Recurse -Force } }
Get-ChildItem $Stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Get-ChildItem $site -Recurse -Filter direct_url.json | Remove-Item -Force

Step "라이선스 목록"
& $P -X utf8 -B -s -I (Join-Path $Repo "win\installer\licenses.py") $Stage $Nupkg $Iscc
if ($LASTEXITCODE -ne 0) { throw "licenses.py 실패" }

Step "묶음 시험"
# --selftest는 앱 안에서 TEMP 아래에 실행마다 별도 설정 폴더를 만든다.
$st = Start-Process -Wait -PassThru -NoNewWindow -FilePath "$Stage\hejo-win.exe" -ArgumentList "--selftest" -RedirectStandardOutput "$Work\tmp\selftest.txt"
Get-Content "$Work\tmp\selftest.txt" -Encoding UTF8 | Select-Object -Last 3
if ($st.ExitCode -ne 0) { throw "--selftest 실패" }
$env:PYTHONPATH = "$Stage\brain;$Stage\voice\win"
& $P -s -c "import hejo.cli, hejo.server, hejo_voice_win, murdic_win.engine, nano_win, onnxruntime, PIL, mcp, numpy; print('import ok')"
if ($LASTEXITCODE -ne 0) { throw "묶음 파이썬 import 실패" }
# 묶음 안의 nano 를 실제로 올려 본다(빠진 꾸러미·모델 파일을 잡는다)
& $P -s -c "import hejo_voice_win as v; ms = v.warmup(); print('nano 올리기', ms, 'ms', v._pipe.engine.label)"
if ($LASTEXITCODE -ne 0) { throw "묶음 파이썬으로 받아쓰기 모델을 올리지 못함" }
Remove-Item Env:\PYTHONPATH
Get-ChildItem $Stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force

Step "개인 정보 훑기"
$scanArgs = @("-X", "utf8", "-B", "-s", "-I", (Join-Path $Repo "win\installer\scan_private_win.py"), $Stage)
if ($Extra) { $scanArgs += @("--extra", $Extra) }
# 훑기 결과가 0 이 아니어도 설치 파일은 만든다(사람이 목록을 보고 판단). 파이썬 stderr 가 PowerShell 오류로 바뀌지 않게 Continue 로 부른다.
$eap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
$env:PYTHONIOENCODING = "utf-8"
& $P @scanArgs 2>&1 | ForEach-Object { "$_" }
$scanRc = $LASTEXITCODE
$ErrorActionPreference = $eap
if ($scanRc -ne 0) { Write-Host "개인 정보 훑기에 걸린 것이 있다(종료 코드 $scanRc). 위 목록을 보고 판단한다." }

Step "설치 파일 만들기"
& $Iscc /Q "/DStage=$Stage" "/DOut=$Out" (Join-Path $Repo "win\installer\hejo.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC 실패" }
if (-not $NoSetupTest) {
# 시험 설치판: 설정 폴더 이름만 다르다(hejo-setuptest)
[IO.File]::WriteAllText("$Stage\support_name.txt", "hejo-setuptest")
& $Iscc /Q "/DStage=$Stage" "/DOut=$Out" /DSetupTest (Join-Path $Repo "win\installer\hejo.iss")
$rc = $LASTEXITCODE
Remove-Item "$Stage\support_name.txt" -Force
if ($rc -ne 0) { throw "ISCC(시험판) 실패" }
}

Step "해시"
# 출력 폴더에 남아 있는 옛 설치 파일과 이번에 생략한 시험판은 목록에 넣지 않는다.
$iss = Get-Content (Join-Path $Repo "win\installer\hejo.iss") -Encoding UTF8 -Raw
$version = [regex]::Match($iss, '(?m)^#define AppVer "([^"]+)"').Groups[1].Value
if (-not $version) { throw "hejo.iss AppVer 누락" }
$base = "hejo-" + $version
$outputs = @("$base-setup.exe")
if (-not $NoSetupTest) { $outputs += "$base-setuptest-setup.exe" }
[string[]]$lines = foreach ($name in $outputs) {
    $file = Get-Item -LiteralPath (Join-Path $Out $name)
    "{0}  {1}  {2}" -f (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLower(), $file.Length, $file.Name
}
[IO.File]::WriteAllLines("$Out\SHA256SUMS.txt", $lines)
$lines
$mb = [math]::Round(((Get-ChildItem $Stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "묶음 폴더 $mb MB"
