param([string]$Target,
      [ValidateSet("otp","health","attention")]$Kind="otp")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$tray = New-Object System.Windows.Forms.NotifyIcon
try {
    $tray.Icon = [System.Drawing.SystemIcons]::Information
    $tray.Text = '服务器 VPN'
    $tray.Visible = $true
    $message = switch ($Kind) {
        'health' { '连续三轮整组不可达，已保留现有连接。请查看面板。' }
        'otp' { '请打开面板，输入本次验证码。' }
        'attention' { '自动登录已暂停，请打开面板查看原因。' }
    }
    $tray.ShowBalloonTip(10000,"$Target 等待确认",$message,[System.Windows.Forms.ToolTipIcon]::Info)
    Start-Sleep -Seconds 13
} finally { $tray.Dispose() }
