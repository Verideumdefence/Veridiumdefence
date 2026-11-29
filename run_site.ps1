$ErrorActionPreference = "Stop"
$env:SITE_PORT = "8001"
$env:SMTP_HOST = $null
$env:SMTP_PORT = $null
$env:SMTP_USER = $null
$env:SMTP_PASSWORD = $null
$env:INQUIRY_EMAIL = $null
$smtpPassword = Read-Host "Gmail app password" -AsSecureString
$plainPassword = $null

try {
    if ($smtpPassword.Length -gt 0) {
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($smtpPassword)
        try {
            $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) -replace "\s", ""
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        }
        $env:SMTP_HOST = "smtp.gmail.com"
        $env:SMTP_PORT = "587"
        $env:SMTP_USER = "veridiumdefence@gmail.com"
        $env:INQUIRY_EMAIL = "veridiumdefence@gmail.com"
        $env:SMTP_PASSWORD = "tekvibyyxdlbxcdl"
        Write-Host "Automatic enquiry email is enabled for this server session."
    } else {
        Write-Host "SMTP is off; enquiries will be saved and an email draft will open."
    }

    & py (Join-Path $PSScriptRoot "server.py")
    exit $LASTEXITCODE
} finally {
    $env:SMTP_PASSWORD = $null
    $plainPassword = $null
    $smtpPassword.Dispose()
}
