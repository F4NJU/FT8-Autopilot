param(
    [string]$Sdk = $env:ANDROID_HOME,
    [string]$Jdk = $env:JAVA_HOME,
    [string]$SigningDir = (Join-Path $env:LOCALAPPDATA 'FT8-AutoPilot-signing'),
    [string]$Zxing = '',
    [string]$Version = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = Split-Path -Parent $PSScriptRoot
$env:JAVA_HOME = $Jdk
$tools = Join-Path $Sdk 'build-tools\35.0.0'
$android = Join-Path $Sdk 'platforms\android-35\android.jar'
if (!$Version) {
    $source = Get-Content -LiteralPath "$root\src\wsjtx_autopilot\__init__.py" -Raw
    $Version = [regex]::Match($source,'__version__ = "([0-9.]+)"').Groups[1].Value
}
if ($Version -notmatch '^(\d{1,3})\.(\d{1,3})\.(\d{1,3})$') { throw 'Invalid Android version' }
$code = 1000000*[int]$Matches[1] + 1000*[int]$Matches[2] + [int]$Matches[3]
$out = "$root\dist-android"
$work = "$root\build-android\$(New-Guid)"
New-Item -ItemType Directory -Force -Path $out,"$work\classes","$work\dex","$work\gen" | Out-Null
if (!$Zxing) {
    $Zxing = "$root\build-android\zxing-core-3.5.3.jar"
    if (!(Test-Path -LiteralPath $Zxing)) {
        Invoke-WebRequest -Uri 'https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar' -OutFile $Zxing
    }
}
$Zxing = (Resolve-Path -LiteralPath $Zxing).Path
if ((Get-FileHash -LiteralPath $Zxing).Hash -ne '8D8064C1636FDAEF7189DD9055C7D59950A8940A12F2293956446EC3C109FD82') { throw 'Invalid ZXing checksum' }
function Invoke-AndroidTool([string]$program) {
    & $program @args
    if ($LASTEXITCODE) {throw "Tool failed: $program ($LASTEXITCODE)"}
}
Invoke-AndroidTool "$tools\aapt2.exe" compile --dir "$PSScriptRoot\res" -o "$work\resources.zip"
New-Item -ItemType Directory -Force -Path "$work\assets" | Out-Null
Copy-Item -LiteralPath "$root\LICENSE","$root\docs\licenses\ZXing.txt" -Destination "$work\assets"
Invoke-AndroidTool "$tools\aapt2.exe" link -A "$work\assets" -I $android --manifest "$PSScriptRoot\AndroidManifest.xml" --version-code $code --version-name $Version --java "$work\gen" -o "$work\app.apk" "$work\resources.zip"
$files = Get-ChildItem "$PSScriptRoot\src","$work\gen" -Recurse -Filter '*.java' -File | Select-Object -ExpandProperty FullName
Invoke-AndroidTool "$Jdk\bin\javac.exe" -encoding UTF-8 --release 8 '-Xlint:-options' -classpath "$android;$Zxing" -d "$work\classes" @files
Invoke-AndroidTool "$Jdk\bin\jar.exe" cf "$work\app.jar" -C "$work\classes" .
Invoke-AndroidTool "$Jdk\bin\java.exe" -cp "$tools\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $android --output "$work\dex" "$work\app.jar" $Zxing
Invoke-AndroidTool "$Jdk\bin\jar.exe" uf "$work\app.apk" -C "$work\dex" classes.dex
Invoke-AndroidTool "$tools\zipalign.exe" -f 4 "$work\app.apk" "$work\aligned.apk"

$SigningDir = [IO.Path]::GetFullPath($SigningDir)
if ($SigningDir.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {throw 'Signing keys must stay outside the checkout'}
New-Item -ItemType Directory -Force -Path $SigningDir | Out-Null
$key = Join-Path $SigningDir 'pilot.p12'
$secret = Join-Path $SigningDir 'pilot.dpapi'
$apk = "$out\FT8-AutoPilot-Android.apk"
try {
    if (!(Test-Path -LiteralPath $secret)) {
        if (Test-Path -LiteralPath $key) {throw 'Missing password for existing key'}
        $bytes = New-Object byte[] 32
        [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
        $secure = ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
        $secure | ConvertFrom-SecureString | Set-Content -LiteralPath $secret
    } else {
        $secure = Get-Content -LiteralPath $secret | ConvertTo-SecureString
        if (!(Test-Path -LiteralPath $key)) {throw 'Signing key missing. Restore the original key.'}
    }
    $env:FT8_SIGN_PASS = ([System.Net.NetworkCredential]::new('', $secure)).Password
    if (!(Test-Path -LiteralPath $key)) {
        Invoke-AndroidTool "$Jdk\bin\keytool.exe" -genkeypair -storetype PKCS12 -keystore $key '-storepass:env' FT8_SIGN_PASS -alias pilot -keyalg RSA -keysize 3072 -validity 12000 -dname 'CN=FT8 AutoPilot, OU=Android, O=F4NJU'
    }
    Invoke-AndroidTool "$Jdk\bin\java.exe" -jar "$tools\lib\apksigner.jar" sign --ks $key --ks-pass env:FT8_SIGN_PASS --ks-key-alias pilot --out $apk "$work\aligned.apk"
} finally {
    Remove-Item Env:\FT8_SIGN_PASS -ErrorAction SilentlyContinue
}
Invoke-AndroidTool "$Jdk\bin\java.exe" -jar "$tools\lib\apksigner.jar" verify --print-certs $apk
Get-FileHash -LiteralPath $apk | Format-List
