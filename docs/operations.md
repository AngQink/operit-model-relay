# 运行与排障

## 验证连接

在电脑 PowerShell 中逐条执行。将域名和 SOCKS 端口换成实际值。每一步预期返回 `{"status":"ok"}`。这些检查都不会加载模型。

```powershell
$site = "model.example.com"
$url = "https://${site}:18443/health"
$map = "${site}:18443:127.0.0.1"

# 1. 本机 Python 服务
curl.exe --noproxy "*" -fsS -m 8 http://127.0.0.1:18081/health

# 2. 本机 Caddy 和证书
curl.exe --noproxy "*" -fsS -m 8 --resolve $map $url

# 3. VPS 经 SSH 隧道回到电脑
ssh relay-host "curl -fsS -m 8 --resolve $map $url"

# 4. VPS 按域名解析
ssh relay-host "getent hosts $site"
ssh relay-host "curl -fsS -m 8 $url"

# 5. 手机所用的代理线路
curl.exe --proxy socks5h://127.0.0.1:1080 -fsS -m 8 $url
```

第 4 步的地址应为 `127.0.0.1`。第 5 步要求电脑已配置同一节点的 SOCKS 代理，也可以直接在手机端验证。`--resolve` 只改变连接地址，保留证书主机名校验。

### 手机验收

1. 在移动网络下启用指定节点，选中本地模型，发送 `/status`。确认能收到状态回复。
2. 发送 `/start`，等待模型就绪，再发送普通消息。检查回复是否逐段显示。
3. 发送 `/stop` 后再次查询状态。模型应保持停止，手机仍能收到回复。

如需验证自动卸载，先发 `/idle 30` 再预热。等待超过 30 秒后查询状态，最后用 `/idle 600` 恢复默认值。

## 启动与维护

手动验收完成后，在第二个 PowerShell 窗口运行以下命令。等待手动进程退出后再注册任务。

```powershell
.\Stop.cmd
pwsh -NoProfile -File .\Install-Task.ps1
Get-ScheduledTask -TaskName ModelRelay
```

任务在当前用户登录时启动，每两分钟补查，已有实例时跳过。主动停止会暂停当前登录会话。立即恢复可运行 `Start.cmd` 并保留窗口，下一次登录时计划任务自动接管。

| 组件 | 运行行为 |
| --- | --- |
| `background.py` | 监控 SSH、Caddy 和转发进程。SSH 断线后按 1 至 30 秒退避重连。 |
| `managed.py` | 通过 Windows Job Object 管理进程树并轮换日志。 |
| `relay.py` | 每个实例一次运行一个推理请求，最多再等待四个。请求体上限 32 MiB。 |
| `llama-server` | 按需启动，先检查健康状态和模型别名，再接收推理请求。 |

### 空闲卸载策略

由转发服务统一计时。请保持 llama-server 的原生休眠关闭，避免休眠后状态查询和预热结果失准。详见[256K 资源占用与唤醒测试](idle-unload.md)。

### 证书与凭据

Caddy 在运行时管理续签。保持 DNS 令牌有效、系统时间准确、证书目录可写。检查本地证书到期日可运行以下命令。

```powershell
Get-ChildItem .\tls -Recurse -Filter *.crt | ForEach-Object {
    $cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new(
        $_.FullName)
    $cert | Select-Object Subject, Issuer, NotAfter
}
```

更换 DNS 令牌后重新执行保存脚本并重启后台。验证新令牌可用后撤销旧令牌。更换模型密钥时先停止服务，移走原有 `key.dpapi`，重新初始化并同步手机配置。

## 故障定位

从第一个失败的检查开始排查。转发服务的 `/health` 只证明请求抵达 Python。模型是否加载应通过 `/status` 判断。

| 现象 | 优先检查 |
| --- | --- |
| 本机 18081 无响应 | 确认用户已登录，查看 launcher.log 和 relay.log，核对密钥及端口占用。 |
| TLS 握手失败 | 核对时间、站点名、证书链和 DNS 令牌权限。检查 https.log，保留证书校验。 |
| 本机 HTTPS 正常，VPS 超时 | 检查 tunnel.log 和 VPS 回环监听，确认端口由当前 SSH 会话持有。 |
| 指定地址可用，域名不可用 | 核对 hosts、cloud-init 模板、远端解析与节点缓存。 |
| HTTP 401 | 核对手机与电脑的模型密钥，确认没有误填 DNS 令牌。 |
| HTTP 429 | 推理队列已满或排队超时，稍后重试。 |
| HTTP 502 或 503 | 检查转发进程、连接上限、模型启动参数、权重和 service.log。 |

### SSH 保活

客户端每 15 秒探测一次失联连接，连续 3 次无响应后断开。服务端可参考 [sshd-keepalive.conf.example](../sshd-keepalive.conf.example) 设置 30 秒间隔和 3 次上限，减少失联会话占用端口的时间。

修改前保留管理连接，核对配置范围与 Match 条件。用 `sshd -t` 校验，再用 `sshd -T` 确认有效值。按系统方式重载后另开会话测试。全局设置会影响其他新连接。

### 验证范围

参考部署已验证手机 HTTPS 状态查询、代理流式控制回复和未认证请求拒绝。离线测试不覆盖真实模型、证书续签或整机重启。部署到新环境后，请分别验收这些环节。
