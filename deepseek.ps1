param([switch]$ResetKey, [switch]$FromClipboard)

$ErrorActionPreference = 'Stop'
$python = Join-Path $HOME 'anaconda3\envs\contract-risk\python.exe'
if (!(Test-Path -LiteralPath $python)) { $python = 'python' }
$file = Join-Path $env:LOCALAPPDATA 'Qiheng\deepseek.xml'
$config = $null
if (!$ResetKey -and !$FromClipboard -and (Test-Path -LiteralPath $file)) {
    $config = Import-Clixml -LiteralPath $file
}
if (!$config) {
    if ($FromClipboard) {
        [void](Read-Host '请现在复制新密钥，回到这里直接按回车读取剪贴板（无需粘贴）')
        $text = ([string](Get-Clipboard -Raw)).Trim()
        if (!$text.StartsWith('sk-', [StringComparison]::Ordinal) -or $text.Length -le 3) {
            throw '剪贴板未找到以 sk- 开头的完整密钥，未保存。'
        }
        $secret = ConvertTo-SecureString -String $text -AsPlainText -Force
        $text = $null
    } else {
        $secret = Read-Host '输入完整 DeepSeek 密钥（隐藏输入，Windows 当前账户加密保存）' -AsSecureString
    }
    $config = [pscustomobject]@{
        Key = $secret
        Verified = [DateTimeOffset]::MinValue.ToString('o')
    }
}
$key = ([System.Net.NetworkCredential]::new('', $config.Key).Password).Trim()
if ($key -eq [string][char]22) {
    throw '终端只收到了 Ctrl+V。请运行 .\deepseek.ps1 -FromClipboard，按提示复制密钥后直接按回车。'
}
if ($key.Contains('*') -or $key.Contains('…')) {
    throw '检测到掩码或省略号，请使用创建时保存的完整密钥。'
}
# 与 backend.cloud 的 Bearer 校验同步，在覆盖已保存凭据前检查输入。
if ($key.Length -gt 4096 -or $key -cnotmatch '\A[a-zA-Z0-9._~+/-]+=*\z') {
    if ($key -match '[\s\p{C}]') { throw '密钥中含空白或不可见字符，请检查复制内容。' }
    throw '密钥为空、过长或格式不符。请只粘贴密钥，不含引号或 Bearer 前缀。'
}
$age = [DateTimeOffset]::Now - [DateTimeOffset]::Parse($config.Verified)
if ($age.TotalHours -ge 24 -or $age.TotalHours -lt 0) {
    Write-Host '请核对 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/'
    if ((Read-Host '确认 deepseek-flash 上下文 1M，高峰未命中输入 2 元、输出 8 元/百万 token？输入 Y 确认') -ne 'Y') {
        throw '未确认计价，已停止。可用 .\start.ps1 本地启动。'
    }
    $config.Verified = [DateTimeOffset]::Now.ToString('o')
    New-Item -ItemType Directory -Force -Path (Split-Path $file) | Out-Null
    $config | Export-Clixml -LiteralPath $file
}
$oldKey = $env:DEEPSEEK_API_KEY
$oldTime = $env:DEEPSEEK_PRICING_VERIFIED_AT
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:DEEPSEEK_API_KEY = $key
    $env:DEEPSEEK_PRICING_VERIFIED_AT = $config.Verified
    & $python -m backend --storage-root (Join-Path $PSScriptRoot 'storage')
} finally {
    Pop-Location
    $env:DEEPSEEK_API_KEY = $oldKey
    $env:DEEPSEEK_PRICING_VERIFIED_AT = $oldTime
}
