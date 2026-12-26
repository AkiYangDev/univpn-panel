# 服务器 VPN 使用说明

[返回首页](../README.md) · [校验安装包](#下载校验) · [检查网卡](#检查网卡) · [常见问题](#常见问题)

## 多个网关

同一个官方客户端一次只能选一条连接。要同时访问两个网关，可以保留当前的 UniVPN，给另一个网关单独开一个本机 SOCKS5 代理。先确认单位允许使用第三方客户端。

以首页截图里的三个环境为例。名称、端口都可以换，客户端要根据网关的认证方式选择。

| 环境 | 客户端 | SSH 走哪条连接 |
| --- | --- | --- |
| 研究区 | [官方 UniVPN](#官方-univpn) | VPN 虚拟网卡 |
| 验证区 | [uvpn](#uvpn) | SOCKS5 `127.0.0.1:12001` |
| 实验室 | [UniSpoke](#unispoke) | SOCKS5 `127.0.0.1:12002` |

1. 先按[首次配置](../README.md#首次配置)连好研究区，确认服务器已有 SSH 响应时间。
2. 在「管理本机配置」里点「新增环境」，选择 uvpn，填写验证区的网关、账号、证书指纹、服务器和本机端口。保存后回到「连接状态」，等首次检测完成。若显示已断开，点「恢复连接」，按提示完成验证。
3. 需要第三个网关时，再新增一个环境。每个代理使用不同的本机端口，同一网关 IP 和端口组合只能添加一次。
4. 确认各组服务器同时显示 SSH 响应时间，再分别打开需要的「自动维护」。[查看重连条件](../README.md#断线后会怎样)

**在终端里连接服务器**

面板不会改系统代理、路由或你已有的 SSH 配置。使用外部 SSH 客户端时，给对应的会话指定上表中的 SOCKS5 地址和端口。直接运行 `ssh 用户名@IP` 不会自动走面板的代理。

## 使用生成的 SSH 配置

每次启动或重载后，面板会为已填写 SSH 用户名的服务器生成独立配置。别名默认加上 `vpn-` 前缀，同名时自动区分。用户名请用字母、数字、下划线、点、连字符或 @，并以字母、数字或下划线开头。鼠标停在终端图标上能看到最终别名。

假设服务器填的是 `198.51.100.22 node-02 operator`。在 PowerShell 运行以下命令，第一条检查配置，第二条才会连接。

```powershell
$conf = "$env:LOCALAPPDATA\UniVPNPanel\ssh_config"
ssh -F $conf -G vpn-node-02 | Select-String '^(hostname|user|proxycommand) '
ssh -F $conf vpn-node-02
```

第一条应显示目标 IP、用户名和面板的代理命令。VS Code 的 Remote-SSH 可以在 `Remote.SSH: Config File` 中选择这份文件。使用默认 OpenSSH 配置的其他工具，可在个人配置开头自行添加 `Include`，指向这个文件的实际绝对路径。请勿直接修改生成文件，重载会重新生成。

每条连接都先检查指定网卡或代理归属。检查不通过会退出，避免流量走错网关。SSH 密钥和终端密码由 OpenSSH 处理，面板中为 NPU 查询保存的密码不会传入终端。

## 导入和导出

按环境导出已保存的显示名称、网关、客户端类型、设备布局、服务器 IP 和别名。账号、密码、证书、代理端口、安装路径和自动维护设置均不导出。导入会替换配置窗口里未保存的输入，先形成草稿，确认并保存后才会生效。

## 托盘和连接记录

双击托盘图标打开网页，右键点对应环境可以请求恢复。诊断结果用于缩小排查范围，网关端口可达不代表认证成功。后台每 4 秒检查一次本机 IPv4 地址和网关出站接口，检测到变化或系统唤醒就请求一轮巡检。这轮检查不会增加连续失败次数。

「连接记录」图表用 24 格覆盖滚动的 24 小时或 7 天。每轮先对成功返回 SSH 标识的机器取平均，再对该格内有响应的轮次取平均。红线表示出现过整组不可达。点击一格可查看时间和样本数。恢复耗时从首次确认整组不可达到再次收到 SSH 响应计算，包括面板未运行的间隔。侧栏的七天统计按自然日计算，可能与滚动窗口不同。

### 官方 UniVPN

先在客户端选好连接和登录账号。面板只在当前选中的连接与配置相符时尝试连接，不会帮你切换账号或断开其他站点。它从 `%APPDATA%\UniVPN\config\*.ini` 读取网关地址和端口，用窗口里可见的用户名核对账号。当前只支持 IPv4 网关。

### uvpn

下载 [uvpn v0.2.1 Windows x64 ZIP](https://github.com/howtomakeaname/univpn-cli/releases/download/v0.2.1/uvpn_v0.2.1_windows_amd64.zip)（[发布页](https://github.com/howtomakeaname/univpn-cli/releases/tag/v0.2.1)），解压后在「客户端程序」中选 `uvpn.exe`。

填写 VPN 账号、密码、本机端口和已向管理员核实的网关证书指纹。这里用叶证书 DER 的 SHA-256，去掉冒号后是 64 位十六进制数。代理只允许访问该环境里列出的服务器 IP。网关要求验证码时，在面板弹窗里输入。

### UniSpoke

下载 [UniSpoke v0.3.3 Windows x64](https://github.com/NixaVulpi/UniSpoke/releases/download/v0.3.3/unispoke-windows-amd64.exe)（[发布页](https://github.com/NixaVulpi/UniSpoke/releases/tag/v0.3.3)）。把 `unispoke-windows-amd64.exe` 放到固定目录，直接选中它。文件名为 `unispoke.exe` 也可以。

填写账号、密码和本机端口。这里用 TCP 传输，证书由客户端校验。若网关使用私有 CA，选择可信的 PEM 文件，按证书填写 TLS 服务名。需要额外转接、只提供证书指纹或要求交互式验证的网关，先确认客户端能独立使用。

## 下载校验

[面板发布页](https://github.com/AkiYangDev/univpn-panel/releases)里有每版对应的 `SHA256SUMS`。在下载目录打开 PowerShell，按需计算文件摘要。

```powershell
Get-FileHash -Algorithm SHA256 .\UniVPN-Panel-Windows-x64.zip
Get-FileHash -Algorithm SHA256 .\python-3.14.11-amd64.exe
Get-FileHash -Algorithm SHA256 .\uvpn_v0.2.1_windows_amd64.zip
Get-FileHash -Algorithm SHA256 .\unispoke-windows-amd64.exe
```

| 文件 | SHA-256 |
| --- | --- |
| [Python 安装包](https://www.python.org/downloads/release/python-31411/) | `6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae` |
| [uvpn 压缩包](https://github.com/howtomakeaname/univpn-cli/releases/download/v0.2.1/SHA256SUMS) | `6351d7c7676dfd97f98cb1716e425734bf05f2cc48001a7932a49e9287b35e56` |
| [UniSpoke 程序](https://github.com/NixaVulpi/UniSpoke/releases/download/v0.3.3/SHA256SUMS) | `3d5e12eba7994b31a839fd7804b5ba02a5a2adee101f3d36f9806aa533d6ab9b` |

联软客户端解压后，右键安装程序 → 属性 → 数字签名，核对签名有效且发布者与单位要求一致。若文件不符，停止安装并向软件提供方核实。

## 检查网卡

连接 VPN 后，在配置窗口填好目标 IP，点「检查网卡」。窗口会列出 Windows 到每台服务器实际选择的网卡。核对名称和描述之后再选择。若目标分走多张网卡，先检查内网路由。面板不会修改路由。

也可以自己在 PowerShell 里查。第一条命令提示输入的是服务器 IP，请别填 VPN 网关。对照接口编号和网卡名称，确认流量经过预期的虚拟网卡。

```powershell
$server = Read-Host "目标服务器 IPv4"
Find-NetRoute -RemoteIPAddress $server | Format-Table InterfaceIndex, InterfaceAlias, DestinationPrefix
Get-NetAdapter | Format-Table ifIndex, Name, InterfaceDescription, Status
```

## 连接状态怎么看

- 点击 IP 或别名可以复制。按 `/` 搜索，点「握手耗时」切换升序、降序和原分组。「只看异常」会保留超时和未检测的机器，能与环境筛选、搜索一起用。耗时从建立连接算到收到 SSH 服务标识，包含代理耗时。
- 「近 7 天可达率」统计最近七个自然日的定时检查。一组里只要有一台服务器能响应，就算这组当次可达。只有一台偶尔超时，这个数字仍可能是 100%。
- 网关暂时不可达时，下一轮再检查。客户端启动前出错，依次等 1、2、5、10 分钟再试。两次手动恢复至少间隔 60 秒。
- 可以勾选「登录 Windows 后在后台巡检」。面板意外退出时，后台守护程序会重新启动面板。电脑休眠时无法检查连接，锁屏时也可能无法操作客户端。

## 断线后接回终端

在服务器执行 `tmux -V` 确认能显示版本。在面板勾选「SSH 断线恢复 · tmux」，再点服务器旁的终端图标。首次登录会创建或接入这台机器对应的会话。普通 SSH 窗口和 VS Code 已有连接不受影响。

登录成功后若网络中断，保留窗口，等面板重新检测到服务器。恢复时只接回原会话，不会重跑命令。服务器重启或 tmux 会话已结束时，无法恢复原现场。正常退出、主动分离、认证失败都不会反复登录。连续短时掉线最多自动重试三次，等待时按 Ctrl+C 可停止。终端用本机 OpenSSH 登录，需要密码或二次验证时仍要本人输入。

## 同时使用 UniVPN 和 FlClash

点网关旁的「诊断」。如果网页打不开，先看系统代理的本地端口是否有程序监听。如果 VPN 连上但机器不通，再看网关出口、服务器走的网卡和 UniVPN 绑定的网卡是否符合预期。网关走 TUN 是排查线索，实际是否冲突取决于分流规则。面板只读取本机状态，不下载 PAC 脚本，也不改路由或系统代理。

## 查询空闲卡

只在需要查看 NPU 时配置。远端需为 Linux，SSH 使用 22 端口，且有 `npu-smi`、`timeout` 和 `nice`。

1. 在「管理本机配置」里把服务器写成 `IP 别名 SSH用户名`。按机器选择双芯片或单芯片的 8 卡布局。双芯片解析覆盖 Ascend 910C，单芯片解析匹配设备名称中含 950 的输出。
2. 通过可信渠道核对主机密钥。当前 Windows 用户的 `%USERPROFILE%\.ssh\known_hosts` 里需要有目标 IP 对应的记录。只有别名、密钥未知或密钥变化时，面板会停止查询。
3. 默认尝试 SSH agent 或默认密钥。用密码登录时，点「SSH 密码…」，填一台机器的 IP。IP 留空会同时设置本组所有已填 SSH 用户名的机器。密码留空则删除已保存的密码。
4. 打开「机器空闲」。面板最多同时查两台，通过 SSH 运行 `npu-smi info`、读取 `/proc/stat` 和 `/proc/meminfo`，用 `df -Pk /` 查询根分区。手动刷新会跳过 60 秒内刚查过的机器。

CPU 利用率取约一秒的采样差值。双芯片卡的显存相加，利用率、功耗和温度取芯片上报值的最大值。缺失的指标显示为「—」。

勾选「每分钟采集」后保持页面可见，切到其他功能时停止。连续空闲按同一台机器的同一张物理卡计算。例如 10 分钟内先空闲的是卡 0，后来只有卡 1 空闲，两张都不算达标。设置了显存门槛时，缺少显存数据的卡不计入。采样只能说明检查时的状态。采样间隔超过 6 分钟、查询失败或重启面板后，重新累计时长。

「重置筛选」只会清空本页的筛选条件，保留已设的后台提醒。设置提醒时，先选持续时间和每卡剩余显存，再选该组的提醒卡数。要更改已保存的条件，先关掉提醒再重新设置。

空闲提醒默认关闭。选择阈值并确认后才会在后台每 5 分钟查询，重启面板后继续。按单机空闲卡数判断，不跨机器相加。命中后自动停止并写入连接记录。也可以主动选「空闲提醒 · 关」。检测到 SSH 认证失败、主机密钥未核对或发生变化时会停止该组提醒。本次面板运行期间，该机器也会暂停自动采集，其他机器仍可正常采集。核对后点对应环境的刷新按钮重试，距上次采集需满 60 秒。

只有整张卡健康、利用率为零，并且进程表明确为空，才算空闲。双芯片卡的两颗芯片都要满足条件。斜纹表示数据不全。页面记录的是采样时的状态，不会预留机器。

## 本机数据

配置和运行记录在 `%LOCALAPPDATA%\UniVPNPanel`，由每个 Windows 用户各自保存。

- 官方 UniVPN 自己保管密码。命令行客户端和 SSH 的密码通过 Windows DPAPI 加密保存，绑定当前用户和对应的连接信息。更换网关、客户端或账号后要重新填写。使用同一 Windows 身份运行的其他程序仍可能读取这些数据。
- uvpn 从标准输入接收密码，UniSpoke 从子进程环境变量接收密码。面板不把验证码写进事件日志。
- 网页只监听 `127.0.0.1:18786`。启动时生成新的访问令牌。请从桌面快捷方式打开网页，别把地址栏里的链接发给别人。配置文件里还有地址、别名、路径和账号，反馈问题时不要上传配置目录。

## 常见问题

**安装时窗口报错**

在解压后的目录打开 PowerShell，执行 `.\setup.cmd`，检查 Python 版本、pip、Tcl/Tk 和依赖源能否访问。首次安装需要联网，不需要 Git。

**官方客户端已连接，面板却没有显示耗时**

先检查网卡和内网路由。当前适配的是联软 UniVPN 的 Windows 界面和 UniVPNCS.exe 进程。定制版的控件名称可能不同，必要时请在客户端手动连接。

**显示等待确认或端口占用**

检查客户端的账号、证书和验证码弹窗。代理端口被其他程序占用时，面板不会接管。改用空闲端口，或者确认原程序没有人在用后自行处理。

**更新、重启和卸载**

免安装版先从托盘退出后台巡检，再解压新版，保留完整目录结构。双击 `ServerVPN.exe` 启动。若安装目录改变，请打开本机配置并重新保存以更新快捷方式。

源码版先点「退出后台巡检」。更新时把新版解压到原目录并重新运行 `setup.cmd`，本机配置另存于用户目录。正常使用时可运行 `start.cmd`。配置变更后面板会在空闲时重载，旧页失效可从桌面重新打开。

卸载前取消勾选登录自启并保存，再退出后台巡检。移除桌面快捷方式和解压目录。如果不再需要配置和已保存的密码，再删除本机数据目录。

## 构建免安装版

在 Windows x64 源码目录运行。输出在 `dist\ServerVPN`，整个目录一起分发。发布包未做代码签名，可核对发布页的 SHA-256。

```powershell
.\setup.cmd --install-only
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm ServerVPN.spec
```

## 运行测试

在 Windows 项目根目录打开 PowerShell。测试使用模拟数据和临时目录，不需要登录真实网关。

```powershell
.\setup.cmd --install-only
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

最后显示 `OK` 即通过。要测试网页交互，另装 Node.js 和 Edge，再运行下面两行。日常使用面板无需安装 Node.js。

```powershell
npm install --no-save --no-package-lock --ignore-scripts playwright@1.62.1
node tests/ui.cjs
```

脚本只使用示例数据。加上 `--screenshots` 可以重新生成首页的两张截图。
