# 服务器 VPN

在 Windows 上**同时连接多个 VPN 网关**，每个网关都可以单独开启**断线自动重连**。

比如，研究区的机器正在跑实验，这时要去验证区查日志。研究区继续用官方 UniVPN，验证区走独立的 SOCKS5 代理，两边的 SSH 终端可以同时开着，不用来回切 VPN。

面板每分钟检查一次各组服务器的 SSH 响应。打开「自动维护」后，连续三轮整组都不通，面板才会尝试恢复这一组的连接。网关要求二次验证时，仍需要你输入验证码。

[下载 Windows 免安装版](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/ServerVPN-Windows-x64.zip) · [首次配置](#首次配置) · [同时连接多个网关](docs/guide.md#多个网关) · [自动重连](#断线后会怎样) · [更新记录](https://github.com/AkiYangDev/univpn-panel/releases)

![三个 VPN 网关下的服务器和 SSH 响应时间，图中均为示例数据](docs/overview.png)

图里的三个网关都在线，只有验证区的 `verify-3` 超时。这时可以先查这台机器，其他连接照常用。

## 工具下载

推荐用 [Windows x64 免安装版](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/ServerVPN-Windows-x64.zip)。完整解压，双击 `ServerVPN.exe`，不用装 Python。保留同目录的 `_internal` 和 `ServerVPNWorker.exe`。VPN 客户端需另装，已装好的可以继续用。

适用于 Windows 10 / 11 x64。打开 SSH 终端需要 Windows OpenSSH 客户端。装了 Windows Terminal 会优先用它，否则打开普通控制台。

- 只有[源码版](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/UniVPN-Panel-Windows-x64.zip)需要 Python 3.11–3.14 x64。[Python 3.14.11 安装包](https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.exe)（[官网](https://www.python.org/downloads/release/python-31411/)）。安装时勾选 `Add python.exe to PATH`，保留 pip 和 Tcl/Tk。
- [联软 UniVPN 安装包](https://download.leagsoft.com/download/UniVPN/win/univpn-win-full-10781.20.0.0727-signed.zip)（[联软下载中心](https://www.leagsoft.com/doc/article/103107.html)）。优先用单位提供的版本。上面的链接对应 10781.20.0.0727，已用它验证过本机连接识别。

同时连几个网关时，还可以用 [uvpn](https://github.com/howtomakeaname/univpn-cli/releases/download/v0.2.1/uvpn_v0.2.1_windows_amd64.zip) 或 [UniSpoke](https://github.com/NixaVulpi/UniSpoke/releases/download/v0.3.3/unispoke-windows-amd64.exe)。这两个是第三方客户端，只用官方 UniVPN 可以跳过。[多网关配置和下载校验](docs/guide.md#多个网关)

## 首次配置

1. 在 UniVPN 里用自己的账号连上网关，先别断开。
2. [下载面板](https://github.com/AkiYangDev/univpn-panel/releases/latest/download/ServerVPN-Windows-x64.zip)，完整解压到准备长期存放的目录。双击 `ServerVPN.exe` 打开「本机配置」。选用源码版时，双击 `setup.cmd` 联网安装依赖。
3. 客户端选「官方 UniVPN」。从「本机连接」里选你刚才连上的那一条，网关地址会自动填好。连接叫什么都行。也可以留空，手填网关 IPv4 和端口，面板会去找本机已保存的连接。
4. 填上自己的 VPN 用户名，在「服务器」里先填一个平时能连的 IP。点「检查网卡」，核对这台机器走的是哪张 VPN 网卡。密码和验证码仍然在 UniVPN 里输。
5. 保留「仅检查连接」，点「保存并打开」。如果 IP 旁边出现了毫秒数，说明已经收到了这台机器的 SSH 响应。到这一步还没有登录服务器。

以后从桌面打开「服务器 VPN」，也可以双击 `ServerVPN.exe`（源码版为 `start.cmd`）。旧版快捷方式仍叫 UniVPN Panel。

已经打开配置窗口时，再点「管理本机配置」会回到原窗口。编辑时可用 `Ctrl+S` 保存，切换环境或关闭窗口前会提醒你处理未保存的修改。

要加机器，点「管理本机配置」，每行写一个 IP。后面可以跟别名和 SSH 用户名。

```text
198.51.100.21
198.51.100.22 node-02
198.51.100.23 node-03 operator
```

示例地址要换成自己的。可以按环境筛选，也可以点「只看异常」找出超时和未检测的机器。点 IP 或别名就能复制，面板不会覆盖你的 SSH 配置。

## 登录服务器

填好 SSH 用户名后，点别名旁的终端图标。面板根据这台服务器所属的网关选路。首次连接请核对主机指纹，登录用自己的 SSH 密钥或在终端输入密码。

面板会生成两份 OpenSSH 配置。平时用 `vpn-node-02` 这样的别名，选 `ssh_config`。想直接输入 `node-02` 或 IP，选 `ssh_config_full`。两份配置都跟着服务器清单更新，命令行、VS Code 和调用 OpenSSH 的工具可以共用。[查看配置步骤](docs/guide.md#使用生成的-ssh-配置)

如果面板显示可达，终端却登不上，可以在本机配置里勾选「自动维护时用已保存的密码验证本组 SSH 登录」，并打开这组的自动维护。面板会分别检查 SSH 响应、登录和命令执行。鼠标停在终端图标上可看结果，点「诊断」可看整组。[验证频率与暂停条件](docs/guide.md#验证-ssh-登录)

给同事配同一批机器时，在「管理本机配置」里选中已保存的环境，点「导出」。对方点「导入」，核对地址后补上自己的账号和客户端信息。文件包含内网地址，请勿公开分享。

## 断线后会怎样

在「连接状态」里，打开需要重连的网关旁边的「自动维护」。默认关闭。关掉网页后，后台会继续检查。

- 只有个别机器超时，面板会标出这些机器，保留 VPN 连接。
- 整组都不通时，约 6 秒和 21 秒后各复检一次。两次复检都不算入自动重连的三轮巡检。网络恢复后，页面会提前更新。
- 多个网关下的服务器同时失去响应时，面板先等 30 秒再考虑自动登录。网关端口仍然不通时会继续等待。
- 即使整组都不通，只要官方 UniVPN 仍在线，或代理还有活动连接，面板就会保留现有会话。
- 网关要求二次验证时，需要你本人输入验证码。遇到证书弹窗或登录结果不明，自动登录会暂停，原因可以在「连接记录」里查到。

双击系统托盘图标打开面板，右键可查看各组状态、检测或恢复指定连接。电脑唤醒、网卡地址或出站接口变化时会立即检查，前 30 秒暂停自动登录。

点网关旁的「诊断」可以检查本机网络、网关端口、网卡路由和代理状态。在「连接记录」选择网关，查看过去 24 小时或 7 天的 SSH 延迟、中断次数和恢复耗时。

如果同时用 FlClash，点「诊断」还可以看系统代理、PAC、本地端口和网关出口。面板会提示可能的路由冲突，保留现有代理设置。

想在 VPN 恢复后继续用原来的终端，先确认服务器装有 [tmux](https://man.openbsd.org/tmux.1)，再勾选「SSH 断线恢复 · tmux」，从面板打开终端。保持面板后台运行和终端窗口打开。连接意外中断后，面板会等 SSH 可达，再接回同一个会话。用密钥或 SSH agent 登录可以省去重输密码。

## 机器空闲

如果你用的是昇腾服务器，还可以在「机器空闲」里看每台机器的八张物理卡。此功能单独开启，需要 SSH 账号和已核对的主机密钥。[配置方法和空闲判断标准](docs/guide.md#查询空闲卡)

在「机器空闲」按 `/` 搜索 IP、别名或环境。找到合适的机器后，点该行右侧的「SSH」直接打开终端，当前筛选和采集会继续保留。两页共用同一个「SSH 断线恢复 · tmux」开关。

展开一台机器，查看每张卡的利用率、显存、功耗、温度，以及整机 CPU、内存和根分区用量。

例如，要找连续空闲 10 分钟、每卡至少剩 48 GiB 的 4 张卡，选 4 张、10 分钟，填 48，勾选「仅看符合」和「每分钟采集」。同一台机器上的同一批卡要在这段时间的每次采样中都达标。

不想一直开着网页，可以先设好时间和显存，再在对应环境的「空闲提醒」里选卡数。后台每 5 分钟查一次，找到后发出 Windows 通知并停止这次提醒。

![按环境查看空闲卡，图中均为示例数据](docs/inventory.png)

## 排障

- **本机连接里找不到网关**　先在 UniVPN 保存连接，再重新打开配置窗口。同一网关存了多个账号时，要手动选一条。
- **VPN 已连接，服务器却显示未检测**　先检查选中的网卡和目标 IP 的路由。面板会跳过没有走指定网卡的地址。
- **关掉网页后还在检测**　点面板左下角的「退出后台巡检」。VPN 客户端会继续运行。

[安装、更新与常见问题](docs/guide.md#常见问题) · [本机保存了哪些数据](docs/guide.md#本机数据) · [运行测试](docs/guide.md#运行测试)

这是独立维护的项目。反馈问题时请隐去账号、网关、服务器地址和浏览器地址栏里的链接。
