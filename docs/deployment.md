# 部署指南

先读[三条路线的对比](routes.md)。所有路线完成第一节，A 随后回到私网配置，B 和 C 继续设置 VPS。只有 C 需要最后的证书步骤。

<a id="prepare"></a>
## 公共准备

以下命令在项目根目录的 PowerShell 7 中运行。使用同一个 Windows 账户完成初始化并运行计划任务。需要 Python、pythonw、pywin32。B、C 还需 OpenSSH 客户端。

```powershell
Get-Command python.exe, pythonw.exe, pwsh.exe
python -m pip install pywin32
python -I test_relay.py
python -I test_profiles.py
```

离线测试使用模拟模型。五项转发测试与六项模式测试通过后，再配置实际推理服务。

| 路径 | 内容 |
| --- | --- |
| `runtime/caddy.exe` | 仅 C 需要。包含 Cloudflare DNS 插件的 Caddy。 |
| `runtime/llama-server.exe` | 与 GPU 和模型兼容的运行时，依赖库放在同一目录。 |
| `models/` | GGUF 权重。示例检查两个分片，启动时传入第一片。 |
| `Start-Model.ps1` | 定义文件名、模型别名、上下文、缓存和设备参数。 |

```powershell
# 仅 C 执行下一行
.\runtime\caddy.exe list-modules | Select-String dns.providers.cloudflare
.\runtime\llama-server.exe --help
```

第一条命令应列出 `dns.providers.cloudflare`。参考构建使用 Caddy 2.11.9 与 Cloudflare 插件 0.2.4。参阅 [Cloudflare 插件说明](https://github.com/caddy-dns/cloudflare)。

核对 `Start-Model.ps1` 的参数，尤其是 CUDA0、MoE 专家层、量化缓存和延迟加载。使用单文件模型时，修改 `$gguf` 并移除 `$part` 的定义与检查。不支持的参数应按运行时帮助调整。保留模型别名 `local-model` 和回环监听。

### 初始化模型密钥

在私有目录中运行 `pwsh -NoProfile -File .\Init-Key.ps1`，按提示输入密码管理器生成的至少 32 个随机十六进制字符。密钥由当前 Windows 账户通过 DPAPI 保存。手机选择 OpenAI 本地，模型名填 `local-model`，密钥填同一值。不要把密钥放进 URL。

在 `background.py` 顶部设置 `PROFILE`。A 使用 `"private"`，现在回到[路线 A](routes.md#a)。B 使用 `"vps-http"`，C 保留 `"vps-https"`。未知值会阻止启动。切换前运行 `.\Stop.cmd` 并等待退出，另行移除不再需要的 Serve 映射。

<a id="vps"></a>
## B 和 C · 连接 VPS 与电脑

B 可直接使用内部别名 `model.example.com`。C 将它统一替换为自己控制的子域名，涉及 Caddyfile、VPS 映射、代理规则、测试命令和 Operit 地址。

| 监听地址 | 位置与用途 |
| --- | --- |
| `127.0.0.1:18080` | 仅 B，VPS 回环入口，转发到电脑 18081。 |
| `127.0.0.1:18443` | 仅 C，VPS 上的 SSH 回环入口，接收代理连接。 |
| `127.0.0.1:18443` | 仅 C，电脑上的 Caddy，负责 TLS 握手与解密。 |
| `127.0.0.1:18081` | 电脑上的 Python 转发服务，执行认证和请求调度。 |
| `127.0.0.1:18082` | 电脑上的 llama-server，仅在加载模型后监听。 |

在 Windows 用户的 `~/.ssh/config` 中配置以下别名。替换主机、账户和私钥路径，经独立渠道核对主机指纹并写入 known_hosts。用 `ssh -o BatchMode=yes relay-host exit` 验证非交互登录。

```sshconfig
Host relay-host
    HostName vps.example.com
    User relay-user
    IdentityFile ~/.ssh/id_ed25519
    StrictHostKeyChecking yes
```

服务端需允许 SSH 远程转发，保持 `GatewayPorts no`。在 VPS 的 `/etc/hosts` 中加入下行。若 cloud-init 管理该文件，同步更新系统实际使用的模板。

```text
127.0.0.1 model.example.com
```

将以下规则放在 Clash 兜底规则之前，替换节点名称。节点须在 VPS 上解析域名并允许访问该回环目标。仅为指定域名配置这条路径。

```yaml
- DOMAIN,model.example.com,RelayNode
```

没有自有域名时将 `HostName` 替换为 VPS 地址。先确认代理只能访问预期的回环入口。B 到这里转到[路线 B](routes.md#b)，跳过余下步骤。

C 的后台会创建 `-R 127.0.0.1:18443:127.0.0.1:18443` 转发。第一个地址属于 VPS，第二个属于电脑。不要另开相同的 SSH 转发。

## C · 配置 DNS 凭据与 HTTPS

模型密钥和 DNS 令牌分别管理。模型密钥用于 Operit 与转发服务之间的认证，DNS 令牌只交给 Caddy，用于签发和续签证书。

1. 在 Cloudflare 创建仅限目标区域的令牌，授予 Zone Read 和 DNS Edit 权限。运行第一条命令，在输入窗口粘贴令牌。
2. 在 `Caddyfile` 中确认站点名与手机地址一致，再运行第二条命令，保持窗口开启。

```powershell
pwsh -NoProfile -STA -File .\Set-CloudflareToken.ps1
.\Start.cmd
```

脚本通过 Windows DPAPI 保存凭据。不要提交或分享 `key.dpapi`、`tls/`、私钥或日志。将 DNS 令牌限制到单个区域后，它仍有权修改该区域内的其他 DNS 记录。

Caddy 向公网 DNS 写入临时 TXT 记录，等待 25 秒后由证书机构完成 [DNS-01 验证](https://letsencrypt.org/docs/challenge-types/)。如解析传播较慢，延长 `propagation_delay`。域名可能出现在公开证书透明度日志中。

### Operit 连接参数

| 字段 | 值 |
| --- | --- |
| 供应商 | OpenAI 本地 |
| 完整接口地址 | `https://model.example.com:18443/v1/chat/completions` |
| 模型名称 | `local-model` |
| API 密钥 | 第一步生成的模型密钥。 |

保持客户端证书校验开启。按[运行与排障](operations.md)完成验证后，再启用登录自动启动。
