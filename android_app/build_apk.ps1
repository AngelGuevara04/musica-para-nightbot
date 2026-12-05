$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$AppDir = $PSScriptRoot
$BuildDir = Join-Path $Root "build\android_apk"
$DistDir = Join-Path $Root "dist"
$OutApk = Join-Path $DistDir "MusicaParaNightbot.apk"

$SdkDir = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "C:\src\android-sdk" }
$JdkDir = if ($env:JAVA_HOME) { $env:JAVA_HOME } else { "C:\src\jdk-17" }
$BuildTools = Join-Path $SdkDir "build-tools\35.0.0"
$AndroidJar = Join-Path $SdkDir "platforms\android-35\android.jar"

$Aapt2 = Join-Path $BuildTools "aapt2.exe"
$D8 = Join-Path $BuildTools "d8.bat"
$ZipAlign = Join-Path $BuildTools "zipalign.exe"
$ApkSigner = Join-Path $BuildTools "apksigner.bat"
$Javac = Join-Path $JdkDir "bin\javac.exe"
$Keystore = Join-Path $env:APPDATA "MusicaParaNightbot\android_release.jks"

if (-not (Test-Path $Keystore)) {
    throw "Missing Android release keystore at $Keystore"
}

if (Test-Path $BuildDir) { Remove-Item $BuildDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path "$BuildDir\res_flat", "$BuildDir\gen", "$BuildDir\classes", "$BuildDir\dex", $DistDir | Out-Null

Write-Host "[1/6] Compiling Android resources with aapt2..."
& $Aapt2 compile --dir (Join-Path $AppDir "res") -o "$BuildDir\res_flat\resources.zip"
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "[2/6] Linking resources & generating R.java..."
& $Aapt2 link `
    -I $AndroidJar `
    --manifest (Join-Path $AppDir "AndroidManifest.xml") `
    --java "$BuildDir\gen" `
    -o "$BuildDir\unaligned.apk" `
    "$BuildDir\res_flat\resources.zip"
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "[3/6] Compiling Java sources with JDK 17..."
$JavaFiles = [System.Collections.Generic.List[string]]::new()
Get-ChildItem "$BuildDir\gen" -Recurse -Filter "*.java" | ForEach-Object { $JavaFiles.Add($_.FullName) }
Get-ChildItem (Join-Path $AppDir "src") -Recurse -Filter "*.java" | ForEach-Object { $JavaFiles.Add($_.FullName) }
& $Javac -encoding UTF-8 -source 11 -target 11 -classpath $AndroidJar -d "$BuildDir\classes" @JavaFiles
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "[4/6] Converting bytecode to DEX with d8..."
$ClassFiles = [System.Collections.Generic.List[string]]::new()
Get-ChildItem "$BuildDir\classes" -Recurse -Filter "*.class" | ForEach-Object { $ClassFiles.Add($_.FullName) }
$env:JAVA_HOME = $JdkDir
& $D8 --min-api 26 --lib $AndroidJar --output "$BuildDir\dex" @ClassFiles
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host "[5/6] Packaging classes.dex into APK..."
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open("$BuildDir\unaligned.apk", [System.IO.Compression.ZipArchiveMode]::Update)
try {
    $dexPath = Join-Path "$BuildDir\dex" "classes.dex"
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $dexPath, "classes.dex", [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
} finally {
    $zip.Dispose()
}

Write-Host "[6/6] Aligning & signing APK..."
& $ZipAlign -f -p 4 "$BuildDir\unaligned.apk" "$BuildDir\aligned.apk"
if ($LASTEXITCODE -ne 0) { exit 1 }

& $ApkSigner sign `
    --ks $Keystore `
    --ks-key-alias nightbotmod `
    --ks-pass "pass:NightbotMod2026!" `
    --key-pass "pass:NightbotMod2026!" `
    --out $OutApk `
    "$BuildDir\aligned.apk"
if ($LASTEXITCODE -ne 0) { exit 1 }

& $ApkSigner verify --print-certs $OutApk
if ($LASTEXITCODE -ne 0) { exit 1 }

$kb = [math]::Round((Get-Item $OutApk).Length / 1KB, 1)
Write-Host "SUCCESS! Signed Android APK ready: $OutApk ($kb KB)"
