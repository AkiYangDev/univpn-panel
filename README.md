# UniVPN Panel

Windows 桌面上的多环境 VPN 控制台。左边管理网关，右边看每台服务器的 SSH 握手耗时。可以只接一套已有的 UniVPN，也可以同时管理独立的本地 SOCKS5 连接。

[下载面板 ZIP](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/UniVPN-Panel-Windows-x64.zip) · [工具下载](#工具下载) · [首次配置](#首次配置) · [机器空闲](#机器空闲) · [排障](#排障)

![连接状态，示例数据](docs/overview.png)

截图中的地址、名称、延迟和可达率都是示例。下载包不含任何可登录环境。项目独立维护，与 VPN 厂商无隶属关系。

## 工具下载

适用于 Windows 10 / 11 x64。**已经能用联软 UniVPN 的同事，只需要检查 Python，再下载面板。** 无需重装 VPN、安装 Git 或手工装 Python 依赖。

| 什么时候需要 | 下载 Windows x64 版本 | 下载后怎么做 |
| --- | --- | --- |
| 所有人 | [UniVPN Panel ZIP](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/UniVPN-Panel-Windows-x64.zip) · [版本记录](https://github.com/AkiYangDev/univpn-panel/releases) | 完整解压到固定目录。装好 Python 后双击 `setup.cmd` |
| 未装 Python 3.11–3.14 x64 | [Python 3.14.11 安装程序](https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.exe) · [Python 官网](https://www.python.org/downloads/release/python-31411/) | 勾选 **Add python.exe to PATH**，保留 pip 和 Tcl/Tk。已有兼容版本可跳过 |
| 使用官方客户端 | [联软 UniVPN Windows ZIP](https://download.leagsoft.com/download/UniVPN/win/univpn-win-full-10781.20.0.0727-signed.zip) · [联软下载中心](https://www.leagsoft.com/doc/article/103107.html) | 优先使用单位指定版本。直链为本机验证过连接识别的 10781.20.0.0727。解压后检查安装程序的数字签名，安装并用自己的账号连接一次 |
| 可选，使用 uvpn 代理 | [uvpn v0.2.1 ZIP](https://github.com/howtomakeaname/univpn-cli/releases/download/v0.2.1/uvpn_v0.2.1_windows_amd64.zip) · [发布页](https://github.com/howtomakeaname/univpn-cli/releases/tag/v0.2.1) | 解压并保留 `uvpn.exe`，在「客户端程序」里浏览选中它 |
| 可选，使用 UniSpoke 代理 | [UniSpoke v0.3.3 EXE](https://github.com/NixaVulpi/UniSpoke/releases/download/v0.3.3/unispoke-windows-amd64.exe) · [发布页](https://github.com/NixaVulpi/UniSpoke/releases/tag/v0.3.3) | 放在固定目录，直接选择 `unispoke-windows-amd64.exe`，无需改名或安装 |

两个代理程序均为第三方工具，按需选择并确认单位允许使用。面板包只含源码和安装脚本，不捆绑任何 VPN 客户端。直链失效时可从同一行的官网或发布页选择对应版本。

<details>
<summary>核对下载文件的 SHA-256 和签名</summary>

在下载目录打开 PowerShell，按需运行以下命令。只检查自己下载的文件。

```powershell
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

</details>

## 首次配置

如果平时用 Windows 官方 UniVPN，按下面 5 步就能检查连接。无需安装 Git，无需编辑代码。

1. 在 Windows 10 / 11 x64 上安装 [Python 3.11–3.14 x64](https://www.python.org/downloads/windows/)，保留 pip 和 Tcl/Tk 组件。先用自己的账号在 UniVPN 成功连接一次，保留连接。记下网关 IP 和端口。
2. 下载并**完整解压**项目到自己的固定目录，双击 `setup.cmd`。首次运行需要联网安装项目依赖，安装完成后出现「本机配置」窗口。
3. 选择「官方 UniVPN」。在「本机连接」里选自己电脑上的连接，网关自动填入。也可以**留空本机连接，直接输入网关 IP 和端口**。如果多个连接指向同一网关，请手动选其中一条。显示名称可以另取。
4. 输入自己的 VPN 用户名，核对客户端程序路径和 VPN 虚拟网卡。服务器框每行填一个内网 IPv4。第一次建议保持「仅检查连接」并点击「保存并打开」。
5. 浏览器里应看到网关已连接、目标 IP 和握手耗时。确认对应环境可达后再按需开启「自动维护」。以后双击桌面的 **UniVPN Panel** 或项目内的 `start.cmd` 即可。修改时点左下角「管理本机配置」。

**连接名没有统一要求。** 例如两个人的本机连接分别叫「研发区」和「办公室」，只要各自选对本机连接和对应网关即可。面板读取本机连接文件中的 GatewayAddress 和 GatewayPort。官方模式的密码、短信验证和证书确认都在 UniVPN 中完成。用户名用于比对界面中可见的账号。

### 示例

下表的 IPv4 属于文档示例地址，请替换成自己获准访问的真实信息。

| 配置项 | 示例 | 如何确定 |
| --- | --- | --- |
| 显示名称 | 研究区 | 用于面板分组，不必等于客户端连接名 |
| 本机连接 | 北京实验室 | UniVPN 客户端里已保存的名称 |
| 网关 | `192.0.2.10:443` | 对照该连接的远程网关及端口 |
| VPN 用户名 | `example-user` | 自己实际登录 VPN 的账号 |
| 客户端程序 | `UniVPN.exe` | 已打开时尝试识别，否则点浏览 |
| VPN 网卡 | 选择实际承载内网目标的那张 | 连接后按下文确认 |
| 服务器 | 每行一台 | 先填一台确认，再添加其余机器 |

服务器列表支持混合填写，格式为 `IP [SSH 别名 [SSH 用户名]]`。别名用于显示、搜索和复制，不写入 OpenSSH 配置。

```text
198.51.100.21
198.51.100.22 node-02
198.51.100.23 node-03 operator
```

如果不知道该选哪张网卡，在 VPN 已连接时打开 PowerShell，输入以下命令并按提示填写**目标服务器** IP。将输出的接口编号与第二条命令的网卡名称对照。若结果是日常上网用的物理网卡，先核对 VPN 内网路由。

```powershell
$server = Read-Host "目标服务器 IPv4"
Find-NetRoute -RemoteIPAddress $server | Format-Table InterfaceIndex, InterfaceAlias, DestinationPrefix
Get-NetAdapter | Format-Table ifIndex, Name, InterfaceDescription, Status
```

## 添加更多环境

在「管理本机配置」里点「新增环境」，一组一组保存。各组的客户端类型和设备类型独立选择，顺序任意。只用官方客户端时可以跳过下面两个工具。

| 客户端 | 准备工作 | 验证与限制 |
| --- | --- | --- |
| 官方 UniVPN | 本机保存连接，填写自己的用户名，选择虚拟网卡 | 只在当前选中的配置匹配时尝试连接。不切换连接，不点断开。不能靠面板让同一个官方客户端同时连接多个站点 |
| [uvpn](https://github.com/howtomakeaname/univpn-cli/releases/tag/v0.2.1) | 自备 `uvpn.exe`，填写自己的账号、密码、独立本地端口和已核对的证书指纹 | 指纹为网关叶证书 DER 的 SHA-256，64 位十六进制。仅将本组服务器加入 /32 允许列表。需要验证码时在面板输入 |
| [UniSpoke](https://github.com/NixaVulpi/UniSpoke/releases/tag/v0.3.3) | 选择上表下载的程序或 `unispoke.exe`，填写账号、密码和独立端口，必要时指定可信 CA 文件和 TLS 服务名 | TCP 模式，使用客户端原生 TLS 校验。需要特殊转接、证书仅提供指纹或交互式二次认证的站点不保证可用 |

仅在组织允许的环境使用相应客户端，按需从可信来源独立获取。此项目不分发 VPN 客户端。命令行模式的代理监听本机回环，各组须用不同端口。配置不会改写系统代理、路由表或 SSH 配置。

### 连接判断与恢复

- 每分钟检查一次 SSH 服务标识。连接页不提交 SSH 登录凭据。毫秒数包含代理建连时间。按 `/` 搜索，点 IP 或别名复制，点「握手耗时」排序。
- 网关连接和服务器可达分开判断。官方模式核对网关进程和每个目标的出接口，路由不匹配就跳过该服务器。uvpn 等到客户端报告 READY 且监听端口归属正确后才验证 SSH。
- 自动维护默认关闭。开启后连续三轮整组不可达才尝试恢复。网关暂不可达会延后，启动前的暂时性故障按 1、2、5、10 分钟退避。若等待验证、证书弹窗或认证结果不明，暂停自动登录并提示。已有活动代理连接时保留会话。手动恢复有 60 秒间隔。
- 近 7 天可达率按实际完成的巡检轮次统计，组内至少一台 SSH 可达即为成功。检查时间不足七天时只使用已有数据。事件记录可按环境筛选。
- 关闭标签页后后台继续运行。可选 Windows 用户登录自启。面板异常退出时守护程序会重新拉起。电脑休眠、锁屏或网关强制重新认证时可能需要人工介入。

## 机器空闲

这是可选功能。仅适用于支持当前 `npu-smi info` 表格格式的 Linux 主机，SSH 端口为 22。仅看连接时无需填写 SSH 账号或密码。

1. 在服务器行补上别名、SSH 用户名。按实际机器选择双芯片或单芯片 8 卡布局。双芯片解析覆盖 Ascend 910C，单芯片解析匹配设备名称含 950 的输出。
2. 从可信渠道核对 SSH 主机密钥，并确保当前 Windows 用户的 `%USERPROFILE%\.ssh\known_hosts` 按目标 **IP** 有对应记录。未知或变更的密钥会阻止查询。仅有别名条目时应先核对对应的目标 IP。
3. 默认尝试本机 SSH agent 或默认密钥。需使用密码时，点击「SSH 密码…」，输入单台服务器的 IP。IP 留空表示应用到本组所有已填 SSH 用户名的机器。不同密码请逐台设置。密码留空表示删除本地保存的 SSH 密码。
4. 切到「机器空闲」。最多并行查询两台，每台只运行一次 `LC_ALL=C timeout 12s nice -n 15 npu-smi info`。结果缓存 5 分钟，手动刷新跳过 60 秒内查过的机器。该页面不会定时重新登录。关闭或隐藏页面后短时间内停止派发新查询。

![物理卡分布，示例数据](docs/inventory.png)

绿色为空闲，灰色为占用，橙色为告警，斜纹为信息不完整。只有整张卡健康、利用率为零且进程表明确为空时才计为空闲。双芯片卡要同时满足这两个芯片的检查。结果为单次采样，不代表资源已预留。

## 账号与数据

- 每个 Windows 用户自行配置。官方客户端保管自己的登录信息。面板保存的命令行 VPN 密码和 SSH 密码用当前用户的 Windows DPAPI 加密，按网关、用户名等信息绑定。更换网关、客户端或账号时需重新录入相应密码。
- uvpn 密码通过标准输入交给子进程，UniSpoke 密码通过该子进程的环境变量交付。验证码只在登录期间处理，不写入事件日志。DPAPI 不能隔离以同一 Windows 身份运行的其他程序。
- 本机配置位于 `%LOCALAPPDATA%\UniVPNPanel`。地址、别名、用户名、路径和运行记录属于敏感元数据，**请勿把此目录、浏览器访问链接、真实截图或客户端配置发到 GitHub**。请只向同事分享项目链接。
- 浏览器服务只绑定 `127.0.0.1:18786`。快捷方式携带本次启动的访问令牌。配置变更后会在空闲时重载，旧页面失效可从桌面重新打开。
- 退出时点击「退出后台巡检」，外部 VPN 客户端由用户自行管理。卸载时关闭登录自启、退出后台巡检，移除桌面快捷方式和解压目录。若不再需要配置，另行移除上述本机数据目录。

## 排障

| 现象 | 处理 |
| --- | --- |
| 本机连接列表为空 | 确认使用同一个 Windows 用户，先用 UniVPN 建立并保存连接后重开配置。当前适配 `%APPDATA%\UniVPN\config\*.ini`，仅支持 IPv4 网关 |
| 同一网关存了多个账号 | 显式选中对应的本机连接，并在 UniVPN 中切到该账号。不同账号不要共用一个面板配置。每个网关端点限一组 |
| 官方客户端已连接，服务器未检测 | 核对目标 IP、TAP 网卡、路由和客户端进程。当前适配 UniVPNCS.exe 及特定 Windows UI 控件，版本或定制界面不同可能需要手动连接 |
| 显示等待确认 | 查看客户端弹窗、用户名和证书。按提示完成验证，等待下次检测或点立即检测。验证码超时后可手动恢复 |
| 代理端口被占用 | 检查已运行的客户端。面板只管理自己记录的进程，不接管其他程序的代理 |
| 机器未启用或信息不完整 | 检查设备布局、用户名、主机密钥以及远端 `timeout`、`nice`、`npu-smi` 是否可用 |
| 安装失败 | 在解压目录的 PowerShell 运行 `.\setup.cmd` 查看输出。确认 Python 和 pip 可用，当前网络可访问依赖源 |

## 开发与验证

在 Windows 项目根目录运行。以下测试使用本地模拟数据和临时目录，不需要连接真实网关。

```powershell
.\setup.cmd --install-only
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

成功时测试末尾显示 `OK`。可用 `node --check ui.js` 额外检查前端语法。提交问题时，请说明 Windows、Python 和对应客户端版本，并先脱敏。
