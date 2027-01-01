$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Invoke-BuildPython {
    & python @args
    if ($LASTEXITCODE -ne 0) { throw "Python failed with exit code $LASTEXITCODE" }
}
Invoke-BuildPython -m pip install -r requirements.txt "pyinstaller>=6.16,<7" pyinstaller-hooks-contrib "resvg-py==0.6.0"
Invoke-BuildPython build_icon.py
Invoke-BuildPython -m unittest discover -v
Invoke-BuildPython -m PyInstaller --clean --noconfirm --onefile --windowed --name QuendaSync --icon QuendaSync.ico --add-data "QuendaSync.ico:." --collect-all keyring --copy-metadata keyring --hidden-import keyring.backends.Windows --hidden-import win32ctypes.pywin32.win32cred desktop.py
$process = Start-Process -FilePath "$PSScriptRoot\dist\QuendaSync.exe" -ArgumentList '--smoke-test' -PassThru
if (-not $process.WaitForExit(60000)) {
    $process.Kill()
    throw 'Windows smoke test timed out'
}
if ($process.ExitCode -ne 0) { throw 'Windows smoke test failed' }
Get-FileHash dist\QuendaSync.exe -Algorithm SHA256
