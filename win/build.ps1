# 윈도우에서 앱을 빌드한다. SDK·NuGet·임시 폴더는 모두 E:\openskydive-win 안.
$R = "E:\openskydive-win"
$env:DOTNET_CLI_HOME = "$R\dotnethome"; $env:NUGET_PACKAGES = "$R\nuget"; $env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
$env:DOTNET_NOLOGO = "1"; $env:DOTNET_CLI_UI_LANGUAGE = "en"; $env:VSLANG = "1033"; $env:TEMP = "$R\tmp"; $env:TMP = "$R\tmp"; $env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = "1"
& "$R\dotnet\dotnet.exe" build "$R\repo\win\app\OsdWin.csproj" -c Release -o "$R\app" -nologo -v q 2>&1 | Select-String -Pattern "error|warn|경고|오류|Build succeeded|빌드했습니다" | Select-Object -First 40
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (-not (Test-Path -LiteralPath "$R\app\hejo-win.exe" -PathType Leaf)) { throw "hejo-win.exe missing" }
exit 0
