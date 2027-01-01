# 手机远程调用本地模型，三条路线怎么选

先看手机能否加入电脑所在的私网，再看是否愿意让 VPS 接触对话内容。模型始终在电脑上运行。三条路线都不要求家庭路由器开放入站端口。

| 选型问题 | A · 无自建服务器 | B · 有 VPS，无自有域名 | C · 有 VPS 和自有域名 |
| --- | --- | --- | --- |
| 手机走哪条路 | Tailscale 私网 | 加密代理，节点负责解析 | 加密代理，节点负责解析 |
| 电脑提供什么入口 | Tailscale Serve | SSH 反向转发至 Python | SSH 反向转发至 Caddy |
| 哪一端解密应用请求 | 电脑上的 Serve | VPS 代理出口可读 HTTP 正文及密钥 | 电脑上的 Caddy |
| 需要维护 | 设备授权、访问策略 | 代理、SSH、内部别名 | B 的组件，加 DNS 权限及证书续签 |
| 外部依赖 | 组网控制服务，部分网络需中继 | 自管 VPS 和代理节点 | 自管 VPS、DNS 托管和证书机构 |
| 主要限制 | 手机 VPN 冲突、跨网中继 | 信任边界大，客户端可能禁用 HTTP | 配置项多，需检查证书生命周期 |
| 示例模式 | `private` | `vps-http` | `vps-https`（默认） |

**个人跨网使用**，没有 VPS 且手机能用 Tailscale，先考虑 A。**已有自管 VPS 和手机代理**，希望节点读不到提示词和密钥，选 C。B 适合在完全受控的环境里理解转发链路或做短期联调。不能信任 VPS 时，优先选 A 或 C。

域名在 C 中用于校验证书。它不会缩短物理线路，也不要求把模型服务放到公网。A 使用服务分配的主机名，B 使用仅节点认识的别名。两者都不要求购买域名。

<a id="a"></a>
## A · 无自建服务器，使用私有组网

```mermaid
flowchart LR
    P["手机 Operit"] -->|"私网 HTTPS"| S["电脑 Tailscale Serve"]
    S -->|"回环 HTTP"| R["relay.py"]
    R -->|"按需启动"| M["llama-server"]
```

手机和电脑加入同一个 Tailscale 网络。两台设备可能直接通信，也可能通过加密中继。无需自行维护公网服务器，仍依赖组网服务。若只想用数据线在本地调试，见文末。

1. 完成[公共准备](deployment.md#prepare)，把 `background.py` 中的 `PROFILE` 设为 `"private"`。运行 `.\Start.cmd`。此模式只管理本机转发和模型进程。
2. 在手机和电脑安装 Tailscale，加入同一私网。核对设备授权、MagicDNS 和 HTTPS 证书设置。按最小权限配置访问策略，只允许需要的设备或身份连接电脑的 TCP 443。公开证书透明度日志可能记录主机名，设备名中不要放个人信息。
3. 在电脑另开 PowerShell，先用 `tailscale serve status` 检查已有映射。确认未占用该入口，再运行下列命令。首次启用时按终端提示完成授权。

```powershell
tailscale serve --bg --https=443 http://127.0.0.1:18081
tailscale serve status
```

4. 复制输出中的完整 HTTPS 主机名。用手机打开 `https://<主机名>/health`，然后在 Operit 填 `https://<主机名>/v1/chat/completions`。保留模型密钥。用移动数据再测一次，避免只验证了同一 Wi-Fi。
5. 停用时，若 443 仅供本示例使用，执行 `tailscale serve --https=443 off` 后复查状态。`Stop.cmd` 只停止本项目，不能移除独立运行的 Serve 配置。

使用 **Serve**，不要启用公开访问的 Funnel。Android 同一用户或工作资料通常只能有一个活动 VPN 服务。若 Clash 已占用系统 VPN，启动 Tailscale 可能让原连接断开，先评估其他应用的联网需求。

参考 [Serve 配置](https://tailscale.com/docs/features/tailscale-serve) · [命令与停用](https://tailscale.com/docs/reference/tailscale-cli/serve) · [HTTPS 证书](https://tailscale.com/kb/1153/enabling-https) · [Android VPN 生命周期](https://developer.android.com/develop/connectivity/vpn)

<a id="b"></a>
## B · 有 VPS，无自有域名，使用内部别名

```mermaid
flowchart LR
    P["手机 Operit"] -->|"加密代理承载 HTTP"| V["VPS 代理出口"]
    V -->|"明文 HTTP"| L["VPS 回环 18080"]
    L -->|"SSH 隧道"| R["电脑 relay.py 18081"]
    R --> M["llama-server"]
```

代理加密手机到节点这一段，SSH 加密节点到电脑这一段。两段之间的 HTTP 请求可以被节点读取或修改。模型密钥随请求发送，持有它的人也能执行控制指令。**只使用自己控制的节点和独立测试密钥，不发送敏感内容。**

1. 完成[公共准备](deployment.md#prepare)和 [VPS 设置](deployment.md#vps)。SSH 主机可以填写 VPS 地址。模型别名用 `model.example.com`，保留为内部映射即可。无需注册这个示例域名。
2. 将 `PROFILE` 设为 `"vps-http"`。运行 `.\Start.cmd`。后台创建 `-R 127.0.0.1:18080:127.0.0.1:18081`。VPS 的 18080 仅监听回环。电脑不启动 Caddy。
3. 先做下列无密钥检查。将 1080 换成本地同节点的 SOCKS 端口。`socks5h` 把目标主机名交给代理解析。

```powershell
ssh relay-host "curl --noproxy '*' -fsS -m 8 http://127.0.0.1:18080/health"
curl.exe --proxy socks5h://127.0.0.1:1080 -fsS -m 8 http://model.example.com:18080/health
```

4. 确认手机规则将该别名固定到指定节点且失败时不会直连，再填写 `http://model.example.com:18080/v1/chat/completions`。如果客户端拒绝明文 HTTP，改选 A 或 C。不要放宽系统安全策略。

仅在 VPS 上解析别名。手机一旦把地址解析到自己的回环，就无法访问电脑。不要允许任意代理用户访问 VPS 的全部回环服务。

<a id="c"></a>
## C · 有 VPS 和自有域名，使用 HTTPS

```mermaid
flowchart LR
    P["手机 Operit"] -->|"HTTPS 经加密代理"| V["VPS 回环 18443"]
    V -->|"SSH 转发 TLS 字节流"| C["电脑 Caddy 18443"]
    C -->|"回环 HTTP"| R["relay.py 18081"]
    R --> M["llama-server"]
```

手机校验证书，TLS 在电脑上的 Caddy 终止。在设备、DNS 和证书信任链可信的前提下，正常转发的 VPS 只接触加密流量，仍可观察目标、时间和流量大小。

1. 保持 `PROFILE = "vps-https"`，按[部署指南](deployment.md)配置自己的子域名、节点解析、DNS-01 和 Caddy。
2. 让手机代理把域名交给指定 VPS 解析。手机地址为 `https://model.example.com:18443/v1/chat/completions`，需替换为证书覆盖的域名。
3. 按[逐层验收](operations.md)依次检查本机、VPS 回环、代理和手机。若从 B 迁移，先停止旧实例，换用新密钥，确认旧的 18080 监听已消失。HTTPS 故障时不会自动切回 HTTP。

## 如何比较稳定性

三条路线共用同一台电脑和模型。先用不加载模型的 `/health` 测网络，再单独测首字时间。保持手机、网络和时间段一致，分别记录 Wi-Fi 和移动数据上的失败次数、耗时中位数、最慢请求及切网恢复时间。首条普通消息还包含模型冷启动，单靠它不能判断线路快慢。

| 路线 | 参考环境的证据 |
| --- | --- |
| A | 按官方说明整理。未做 Tailscale 手机跨网实测。 |
| B | 早期部署验证过 VPS 回环与代理健康检查。当前示例更换了端口，未重新做手机全链路验收。 |
| C | 参考部署曾用手机验证 HTTPS 状态查询。近期重连检查通过电脑代理完成。未做三条路线的同条件速度对比。 |

### 只在电脑旁调试

在自己已授权的 Android 设备上，可用 A 的 `private` 模式配合 USB 调试。执行 `adb reverse --no-rebind tcp:18081 tcp:18081` 后，手机访问 `http://127.0.0.1:18081/health`。仅在本次映射创建成功时，用 `adb reverse --remove tcp:18081` 撤销。拔线后此路径失效。
