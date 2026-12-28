$ErrorActionPreference='Stop'
$dir=Join-Path $PSScriptRoot 'tls'
[void][IO.Directory]::CreateDirectory($dir)
$user=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls.exe $dir /inheritance:r /grant:r "*$($user):(OI)(CI)F" '*S-1-5-18:(OI)(CI)F'
if($LASTEXITCODE){throw 'Cannot restrict tls directory'}
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()
$form=[Windows.Forms.Form]@{Text='Operit HTTPS  |  Cloudflare';StartPosition='CenterScreen';TopMost=$true;Width=590;Height=235;MaximizeBox=$false;FormBorderStyle='FixedDialog'}
$label=[Windows.Forms.Label]@{Left=21;Top=18;Width=540;Height=54;Text="请粘贴 Model-HTTPS 的 API 令牌。`r`n仅保存到此 Windows 用户的 DPAPI 加密文件。"}
$field=[Windows.Forms.TextBox]@{Left=22;Top=76;Width=520;UseSystemPasswordChar=$true;MaxLength=512}
$ok=[Windows.Forms.Button]@{Text='加密保存';Left=304;Top=128;Width=113;Height=36}
$cancel=[Windows.Forms.Button]@{Text='取消';Left=429;Top=128;Width=113;Height=36;DialogResult='Cancel'}
$form.Controls.AddRange(@($label,$field,$ok,$cancel))
$form.AcceptButton=$ok
$form.CancelButton=$cancel
$ok.Add_Click({
    if ($field.Text.Trim() -notmatch '^[A-Za-z0-9_-]{30,256}$') {$label.Text='令牌格式不符，请复制令牌本身，不要包含命令或引号。';return}
    try {
        $field.Text.Trim() | ConvertTo-SecureString -AsPlainText | ConvertFrom-SecureString | Set-Content -Encoding ascii -LiteralPath "$PSScriptRoot\tls\cloudflare.dpapi"
        $field.Clear()
        $form.Close()
    } catch {$label.Text='加密保存未成功，请取消并告知。'}
})
$form.Add_Shown({$form.Activate();$field.Focus()})
[void]$form.ShowDialog()
$form.Dispose()
