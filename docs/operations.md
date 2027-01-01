# 运行与排障

## 分层验收

所有路线先在电脑运行 `curl.exe --noproxy "*" -fsS http://127.0.0.1:18081/health`。预期收到 `{"status":"ok"}`。再从手机访问对应入口的 `/health` 与 `/v1/models`。后者未携带模型密钥时应返回 401。若出现证书错误，停止测试并检查主机名、时间和信任链。

| 路线 | 下一步 | 失败时检查 |
| --- | --- | --- |
| A | [私网入口](routes.md#a) | 两端在线、访问策略、Serve 状态和手机 VPN 冲突 |
| B | [节点内部别名](routes.md#b) | 18080 回环、远端解析、手机 HTTP 限制 |
| C | 以下五步 | 每次只排查第一个失败的环节 |

### C · 验证 HTTPS 连接

在电脑 PowerShell 中逐条执行。将域名和 SOCKS 端口换成实际值。除地址查询外，预期返回 `{"status":"ok"}`。这些检查都不会加载模型。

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
| `background.py` | 监控转发进程，B、C 管理 SSH，仅 C 管理 Caddy。SSH 断线后按 1 至 30 秒退避重连。 |
| `managed.py` | 通过 Windows Job Object 管理进程树并轮换日志。 |
| `relay.py` | 每个实例一次运行一个推理请求，最多再等待四个。请求体上限 32 MiB。 |
| `llama-server` | 按需启动，先检查健康状态和模型别名，再接收推理请求。 |

### 空闲卸载策略

由转发服务统一计时。请保持 llama-server 的原生休眠关闭，避免休眠后状态查询和预热结果失准。详见[256K 资源占用与唤醒测试](idle-unload.md)。

### 证书与凭据

仅 C 需要证书维护。Caddy 在运行时管理续签。保持 DNS 令牌有效、系统时间准确、证书目录可写。检查本地证书到期日可运行以下命令。

```powershell
Get-ChildItem .\tls -Recurse -Filter *.crt | ForEach-Object {
    $cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new(
        $_.FullName)
    $cert | Select-Object Subject, Issuer, NotAfter
}
```

C 更换 DNS 令牌后重新执行保存脚本并重启后台。验证新令牌可用后撤销旧令牌。更换模型密钥时先停止服务，移走原有 `key.dpapi`，重新初始化并同步手机配置。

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

### B 和 C · 先判断是否有旧连接占住端口

电脑主动连接 VPS，手机请求沿反向转发回到电脑。两条路径分别选路。切换电脑上的 SSH 出口不会自动改变手机代理。

1. 查看 `launcher.log` 中的 SSH 启动和退出时间。将 VPS 日志与本地日志换算到同一时区。若出现 `Address already in use`，在 VPS 上用 `ss -lntp 'sport = :18443'` 核对监听归属。B 把端口换为 18080。
2. 从 VPS 访问对应的回环健康检查。套接字仍在监听时，请求也可能超时。核实旧会话与当前管理连接的区别，避免批量结束 SSH 进程。
3. 电脑端 `ServerAliveInterval=15`、`ServerAliveCountMax=3`。服务端[示例](../sshd-keepalive.conf.example)用 10 秒间隔和 3 次上限。无响应时，名义探测窗口约为 45 秒和 30 秒。两端独立计时，重连还受路由和退避影响。短暂网络波动也可能让更短的保活触发断开。
4. 修改前确认有备用登录渠道，保留原会话。先用 `sshd -t` 校验语法，再用 `sshd -T` 查看全局值。有 `Match` 时，用 `sshd -T -C user=relay-user,host=client.example.com,addr=192.0.2.10` 换入实际客户端信息核对。按系统方式重载，再另开公钥会话验证。全局设置影响所有新连接。

SSH 登录优先使用公钥。若要停用密码和键盘交互，先确认所有管理账户均有替代登录方式，并检查多因素认证是否依赖键盘交互。仓库示例不会替你修改登录策略。

### 可选的电脑端选路

默认 `PREFER_PHYSICAL = False`，SSH 遵循系统路由。若电脑的全局代理与隧道依赖同一台 VPS，代理切换可能一并中断 SSH。只有在允许直连、目标有可达的 IPv4 地址且你希望绕开这种依赖时，才将该值改为 `True`。

后台尝试从有默认路由的物理网卡选取源 IPv4，通过 `ssh -b` 绑定。它不修改系统路由。VPN、透明代理或 SSH 的跳板配置仍可能影响实际路径。用以下命令检查 `launcher.log` 所列进程的本地接口，并在服务端核对连接来源。不要公开地址或完整日志。

```powershell
$sshPid = Read-Host '输入当前隧道的进程号'
Get-NetTCPConnection -OwningProcess $sshPid -State Established |
    ForEach-Object { Get-NetIPAddress -IPAddress $_.LocalAddress } |
    Select-Object InterfaceAlias
```

找不到合适地址时直接使用默认路径。两次绑定尝试均在 60 秒内退出时，之后 600 秒内的重试走系统默认路径。到期后只有下次重连才重新选路，健康连接保持不动。日志中的 `physical` 表示尝试绑定源地址，`default` 也不保证流量一定经过代理。

### UDP 指标能说明什么

SSH 转发使用 TCP。只有其他环节实际使用 UDP 时，才需要进一步关联 UDP 指标。在 Linux 上可间隔采样 `nstat -az UdpInDatagrams UdpRcvbufErrors` 和 `ss -uanmp`，比较同一时段的增量与套接字丢弃数。系统累计值包含其他进程，已经关闭的套接字可能无法追溯。不要用全机累计值计算这条隧道的丢包率。

### 参考部署的重连测试

在同一台电脑上，绑定物理网卡和默认代理路径各做 30 次 SSH 请求往返，均完成。前者中位数 96.5 ms、最大值 157 ms，后者中位数 104 ms、最大值 196 ms。该短测只反映这两条电脑出口，当时的最大值无法预测长期稳定性。

在没有模型请求时结束单个隧道进程，约 2.3 秒后后台重新启动 SSH。第 5 秒经电脑代理复查，健康检查返回 200，未认证请求返回 401。未模拟持续断网，未在此次切换后重新进行手机实测。三条路线的证据范围见[选型说明](routes.md)。

参考 [SSH 源地址绑定](https://man.openbsd.org/ssh#b) · [客户端保活](https://man.openbsd.org/ssh_config#ServerAliveInterval) · [服务端保活](https://man.openbsd.org/sshd_config#ClientAliveInterval) · [配置检查](https://man.openbsd.org/sshd#T)
