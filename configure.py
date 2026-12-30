"""Native per-user editor. Secrets never enter the browser or the command line."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import subprocess, time, msvcrt
from tkinter import (
    Tk,
    Toplevel,
    StringVar,
    Text,
    BooleanVar,
    filedialog,
    messagebox,
    ttk,
    simpledialog,
)
import psutil
import profiles as cfg
import runtime, sharing, json

KINDS = {"官方 UniVPN": "official", "uvpn (univpn-cli)": "uvpn", "UniSpoke": "unispoke"}
BOARDS = {"仅检查连接": "off", "双芯片 / 8 卡": "dual", "单芯片 / 8 卡": "single"}


def parse_hosts(text, previous):
    result = []
    seen = {}
    for row, line in enumerate(text.splitlines(), 1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) > 3:
            raise ValueError(f"服务器第 {row} 行多了一项，只填 IP、别名和 SSH 用户名。")
        try:
            ip = cfg.ipv4(fields[0])
        except ValueError:
            raise ValueError(f"服务器第 {row} 行需要一个有效的 IPv4 地址。") from None
        if ip in seen:
            raise ValueError(f"服务器第 {row} 行与第 {seen[ip]} 行的 IP 重复。")
        seen[ip] = row
        alias = fields[1] if len(fields) > 1 else ip
        username = fields[2] if len(fields) > 2 else ""
        host = dict(ip=ip, alias=alias, user=username)
        for old in previous:
            if old["ip"] == ip and old["user"] == username and old.get("secret"):
                host["secret"] = old["secret"]
        result.append(host)
    return result


def route_report(hosts, adapters):
    # Ask Windows about routing only. Never open a connection or choose a NIC silently.
    names = {cfg.interface(guid): label for label, guid in adapters.items()}
    names.pop(0, None)
    rows = [(host["ip"], names.get(cfg.best(host["ip"]))) for host in hosts]
    routes = {label for _, label in rows}
    return rows, next(iter(routes)) if len(routes) == 1 else None


def locate(kind):
    for p in psutil.process_iter(["name", "exe"]):
        if (p.info["name"] or "").lower() in cfg.BINARIES[kind] and p.info["exe"]:
            return p.info["exe"]
    return ""


TITLE = "服务器 VPN · 本机配置"


def activate_editor(pid):
    import win32gui as gui, win32process, win32con

    found = []

    def match(hwnd, _):
        if (
            gui.GetWindowText(hwnd) == TITLE
            and win32process.GetWindowThreadProcessId(hwnd)[1] == pid
        ):
            found.append(hwnd)

    gui.EnumWindows(match, None)
    if not found:
        return False
    hwnd = found[0]
    if gui.IsIconic(hwnd):
        gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    target = (
        gui.GetLastActivePopup(hwnd) if hasattr(gui, "GetLastActivePopup") else hwnd
    )
    try:
        gui.SetForegroundWindow(target)
    except gui.error:
        gui.FlashWindow(hwnd, True)
    return True


def editor_lock():
    cfg.DATA.mkdir(parents=True, exist_ok=True)
    path = cfg.DATA / "editor.pid"
    handle = (cfg.DATA / "editor.lock").open("a+b")
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        for _ in range(60):
            try:
                if activate_editor(int(path.read_text())):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        return None
    path.write_text(str(psutil.Process().pid))
    return handle


class Editor:
    def __init__(self, win):
        self.win = win
        win.title(TITLE)
        win.iconbitmap(str(cfg.ROOT / "vpn.ico"))
        win.protocol("WM_DELETE_WINDOW", self.close)
        self.items = cfg.groups() if cfg.CONFIG.exists() else []
        self.sites = cfg.sites()
        try:
            self.adapters = {
                row["Name"] + "  /  " + row["InterfaceDescription"]: guid
                for guid, row in cfg.adapters().items()
            }
        except Exception:
            self.adapters = {}
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        body = ttk.Frame(win, padding=(24, 14))
        self.body = body
        body.grid(sticky="nsew")
        body.columnconfigure(1, weight=1)
        self.fields = {}
        self.widgets = {}
        self.row = 0
        self.field("pick", "当前环境", [], self.load)
        self.field("name", "显示名称")
        self.field("kind", "客户端", list(KINDS), self.kind)
        self.field("profile", "本机连接", list(self.sites), self.choose, editable=True)
        self.field("gateway", "网关 IPv4:端口")
        self.field("user", "VPN 用户名")
        self.field("password", "VPN 密码", secret=True)
        self.field("exe", "客户端程序", browse=True)
        self.field("adapter", "VPN 网卡", list(self.adapters))
        self.widgets["adapter"][1].grid_configure(columnspan=1)
        check = ttk.Button(body, text="检查网卡", command=self.check_routes)
        check.grid(row=self.row - 1, column=2, padx=(5, 0))
        self.widgets["adapter"].append(check)
        self.field("port", "本机 SOCKS5 端口")
        self.field("pin", "证书 SHA-256")
        self.field("server_name", "TLS 服务名（可选）")
        self.field("ca", "CA 文件（可选）", browse=True)
        self.hint = ttk.Label(body, foreground="#495569", wraplength=620)
        self.hint.grid(row=self.row, column=0, columnspan=3, sticky="w", pady=6)
        self.row += 1
        self.field("board", "NPU 查询", list(BOARDS))
        ttk.Label(
            body,
            text="服务器，每行填 IP，后面可加别名和 SSH 用户名，例如 192.0.2.21  node-01  operator",
        ).grid(row=self.row, column=0, columnspan=3, sticky="w", pady=(6, 3))
        self.row += 1
        box = ttk.Frame(body)
        box.grid(row=self.row, column=0, columnspan=3, sticky="nsew")
        self.hosts = Text(
            box,
            width=72,
            height=8,
            font=("Consolas", 10),
            wrap="none",
            undo=True,
            maxundo=100,
            padx=6,
            pady=4,
        )
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.hosts.yview)
        scroll.pack(side="right", fill="y")
        self.hosts.configure(yscrollcommand=scroll.set)
        self.hosts.pack(fill="both", expand=True)
        body.rowconfigure(self.row, weight=1)
        self.row += 1
        self.verify_login = BooleanVar(value=False)
        self.startup = BooleanVar(value=self.shortcut(True).exists())
        options = ttk.Frame(body)
        options.grid(row=self.row, column=0, columnspan=3, sticky="w", pady=9)
        ttk.Checkbutton(
            options, text="登录 Windows 后在后台巡检", variable=self.startup
        ).pack(side="left", padx=(0, 20))
        ttk.Checkbutton(
            options,
            text="自动维护时用已保存的密码验证本组 SSH 登录",
            variable=self.verify_login,
        ).pack(side="left")
        self.row += 1
        actions = ttk.Frame(body)
        actions.grid(row=self.row, column=0, columnspan=3, sticky="ew")
        for text, action in [
            ("新增环境", self.new),
            ("导入", self.import_group),
            ("导出", self.export_group),
            ("删除当前", self.delete),
            ("SSH 密码…", self.ssh),
            ("保存", self.save),
            ("保存并打开", self.launch),
        ]:
            ttk.Button(actions, text=text, command=action).pack(
                side="left", padx=(0, 8)
            )
        self.refresh(0)
        win.bind("<Control-s>", lambda _: self.save())
        win.update_idletasks()
        win.minsize(win.winfo_reqwidth(), min(515, win.winfo_reqheight()))

    def snapshot(self):
        return (
            tuple(
                v.get() for k, v in self.fields.items() if k not in ("pick", "password")
            ),
            self.hosts.get("1.0", "end-1c"),
            self.startup.get(),
            self.verify_login.get(),
        )

    def can_leave(self):
        if self.snapshot() == self.clean and not self.fields["password"].get():
            return True
        return messagebox.askyesno(
            "尚未保存",
            "放弃当前环境的修改吗？选择「否」可继续编辑。",
            default="no",
            parent=self.win,
        )

    def close(self):
        if self.can_leave():
            self.win.destroy()

    def field(
        self,
        key,
        label,
        choices=None,
        callback=None,
        editable=False,
        secret=False,
        browse=False,
    ):
        v = self.fields[key] = StringVar()
        lab = ttk.Label(self.body, text=label, width=20)
        lab.grid(row=self.row, column=0, sticky="w")
        if choices is not None:
            w = ttk.Combobox(
                self.body,
                textvariable=v,
                values=choices,
                state="normal" if editable else "readonly",
            )
            if callback:
                w.bind("<<ComboboxSelected>>", callback)
        else:
            w = ttk.Entry(self.body, textvariable=v, show="●" if secret else "")
        w.grid(
            row=self.row, column=1, columnspan=1 if browse else 2, sticky="ew", pady=3
        )
        self.widgets[key] = [lab, w]
        if browse:

            def select():
                f = filedialog.askopenfilename()
                if f:
                    v.set(f)

            btn = ttk.Button(self.body, text="浏览…", command=select)
            btn.grid(row=self.row, column=2, padx=(5, 0))
            self.widgets[key].append(btn)
        self.row += 1

    def refresh(self, i):
        self.widgets["pick"][1]["values"] = [g["name"] for g in self.items] + [
            "＋ 新环境"
        ]
        self.widgets["pick"][1].current(i)
        self.load()

    def load(self, event=None):
        pick = self.widgets["pick"][1]
        if event is not None:
            if pick.current() == self.index:
                return
            if not self.can_leave():
                pick.current(self.index)
                return
        self.index = pick.current()
        g = self.items[self.index] if self.index < len(self.items) else {}
        self.verify_login.set(g.get("verify_login") is True)
        for k, v in self.fields.items():
            if k != "pick":
                v.set(g.get(k, ""))
        self.fields["kind"].set(
            next(k for k, v in KINDS.items() if v == g.get("kind", "official"))
        )
        self.fields["board"].set(
            next(k for k, v in BOARDS.items() if v == g.get("board", "off"))
        )
        self.fields["adapter"].set(
            next((k for k, v in self.adapters.items() if v == g.get("adapter")), "")
        )
        self.hosts.delete("1.0", "end")
        self.hosts.insert(
            "1.0",
            "\n".join(
                "  ".join((h["ip"], h["alias"], h["user"])).rstrip()
                for h in g.get("hosts", [])
            ),
        )
        self.hosts.edit_reset()
        self.kind()
        self.clean = self.snapshot()

    def new(self):
        if self.can_leave():
            self.refresh(len(self.items))

    def kind(self, event=None):
        kind = KINDS[self.fields["kind"].get()]
        enabled = {
            "official": {"profile", "adapter"},
            "uvpn": {"port", "password", "pin"},
            "unispoke": {"port", "password", "server_name", "ca"},
        }[kind]
        for key in (
            "profile",
            "adapter",
            "port",
            "password",
            "pin",
            "server_name",
            "ca",
        ):
            for w in self.widgets[key]:
                if key in enabled:
                    w.grid()
                else:
                    w.grid_remove()
        if event or not self.fields["exe"].get():
            self.fields["exe"].set(locate(kind))
        if event:
            self.fields["password"].set("")
        self.hint.configure(
            text={
                "official": "选择已保存的连接，或填写网关来匹配。密码和验证码在 UniVPN 里输入。填好服务器 IP 后，可点「检查网卡」核对路由。",
                "uvpn": "先核对网关证书指纹（64 位十六进制）。新环境需填写密码，更新同一账号时留空保留原密码。",
                "unispoke": "用网关证书中的 DNS 名作 TLS 服务名；私有 CA 请选择可信 PEM。更新同一账号时留空保留密码。",
            }[kind]
        )

    def check_routes(self):
        try:
            hosts = parse_hosts(self.hosts.get("1.0", "end"), [])
            if not hosts:
                raise ValueError("请在下方填入至少一台服务器的 IP，再点检查网卡。")
            rows, candidate = route_report(hosts, self.adapters)
        except ValueError as exc:
            messagebox.showwarning("检查网卡", str(exc), parent=self.win)
            self.hosts.focus_set()
            return
        dialog = Toplevel(self.win)
        dialog.title("检查网卡")
        dialog.transient(self.win)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        text = (
            "所有目标都走同一张网卡。请确认它是 VPN 虚拟网卡，再点「使用这张网卡」。"
            if candidate
            else "未找到统一的出站网卡。请检查 VPN 和路由，当前选择保持不变。"
        )
        ttk.Label(dialog, text=text, wraplength=630).grid(
            row=0, column=0, padx=18, pady=16, sticky="w"
        )
        table = ttk.Treeview(
            dialog, columns=("ip", "nic"), show="headings", height=min(10, len(rows))
        )
        table.heading("ip", text="服务器 IP", anchor="w")
        table.heading("nic", text="Windows 当前使用的网卡", anchor="w")
        table.column("ip", width=154, stretch=False)
        table.column("nic", width=465)
        for ip, label in rows:
            table.insert(
                "", "end", values=(ip, label or "未找到，请连接 VPN 后重新打开配置")
            )
        scroll = ttk.Scrollbar(dialog, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        table.grid(row=1, column=0, sticky="nsew", padx=(18, 0))
        scroll.grid(row=1, column=1, sticky="ns", padx=(0, 18))
        bar = ttk.Frame(dialog)
        bar.grid(row=2, column=0, pady=14, sticky="e")

        def use():
            self.fields["adapter"].set(candidate)
            dialog.destroy()

        if candidate:
            ttk.Button(bar, text="使用这张网卡", command=use).pack(side="left", padx=8)
        ttk.Button(bar, text="关闭", command=dialog.destroy).pack(side="left")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()

    def choose(self, event=None):
        profile = self.fields["profile"].get()
        self.fields["gateway"].set(self.sites[profile])
        if not self.fields["name"].get():
            import re

            self.fields["name"].set(
                re.sub(r"[^\w .()-]", "_", profile)[:24].lstrip("-")
            )

    def form(self):
        v = {k: x.get().strip() for k, x in self.fields.items() if k != "password"}
        kind = KINDS[v["kind"]]
        exe = Path(v["exe"].strip('"'))
        if not exe.is_file() or exe.name.lower() not in cfg.BINARIES[kind]:
            raise ValueError("请选择 " + " 或 ".join(cfg.BINARIES[kind]))
        cfg.endpoint(v["gateway"])
        g = dict(
            name=v["name"],
            kind=kind,
            user=v["user"],
            gateway=v["gateway"],
            board=BOARDS[v["board"]],
            verify_login=self.verify_login.get() is True,
            exe=str(exe.resolve()),
        )
        old = self.items[self.index] if self.index < len(self.items) else {}
        if kind == "official":
            g["profile"] = cfg.match_site(g["gateway"], v["profile"], cfg.sites())
            if v["adapter"] not in self.adapters:
                raise ValueError(
                    "请选择 UniVPN 实际使用的虚拟网卡。可先连接 UniVPN 再打开配置。"
                )
            g["adapter"] = self.adapters[v["adapter"]]
        else:
            if not v["port"].isdecimal():
                raise ValueError("请输入本机 SOCKS5 端口")
            g["port"] = int(v["port"])
            if kind == "uvpn":
                g["pin"] = v["pin"].replace(":", "").lower()
            else:
                g.update(ca=v["ca"], server_name=v["server_name"])
                if g["ca"] and not Path(g["ca"]).is_file():
                    raise ValueError("未找到 CA 文件")
        same = bool(old) and cfg.identity(g) == cfg.identity(old)
        if kind != "official":
            if self.fields["password"].get():
                cfg.set_secret(g, cfg.identity(g), self.fields["password"].get())
            elif same:
                g["secret"] = old["secret"]
        g["hosts"] = parse_hosts(
            self.hosts.get("1.0", "end"), old["hosts"] if same else []
        )
        return g

    def save(self, silent=False):
        try:
            if (cfg.groups() if cfg.CONFIG.exists() else []) != self.items:
                raise ValueError("配置已在其他窗口更改，请关闭后重新打开。")
            g = self.form()
            items = self.items.copy()
            items[self.index : self.index + 1] = [g]
            cfg.save(cfg.CONFIG, cfg.validate(items))
            self.items = items
            self.refresh(self.index)
            shortcuts(self.startup.get())
            if not silent:
                messagebox.showinfo("已保存", "本机配置已保存。请从桌面快捷方式打开。")
            return True
        except Exception as e:
            messagebox.showerror(
                "未完成", str(e) if isinstance(e, ValueError) else type(e).__name__
            )
            return False

    def ssh(self):
        if not self.save(True):
            return
        g = self.items[self.index]
        addr = simpledialog.askstring(
            "SSH 密码",
            "填写已列出的单台服务器 IP。留空为本组所有已填 SSH 用户名的服务器设置相同密码。",
        )
        if addr is None:
            return
        selected = [
            h
            for h in g["hosts"]
            if h["user"] and (not addr.strip() or h["ip"] == addr.strip())
        ]
        if not selected:
            return messagebox.showwarning("无匹配", "请先为目标机器填写 SSH 用户名。")
        value = simpledialog.askstring(
            "SSH 密码",
            f"为 {len(selected)} 台设置 SSH 密码，留空删除密码。仅保存在本机。",
            show="●",
        )
        if value is None:
            return
        if value and value != simpledialog.askstring(
            "确认密码", "请再次输入", show="●"
        ):
            return messagebox.showwarning("未保存", "两次输入不同。")
        if cfg.groups() != self.items:
            return messagebox.showwarning("未保存", "配置已更改，请重新打开。")
        for h in selected:
            if value:
                cfg.set_secret(h, cfg.identity(g, h), value)
            else:
                h.pop("secret", None)
        cfg.save(cfg.CONFIG, self.items)
        messagebox.showinfo(
            "已保存", "SSH 密码设置已更新。查询前请先独立核对各服务器的 SSH 主机密钥。"
        )

    def export_group(self):
        if self.index >= len(self.items):
            return messagebox.showinfo("导出", "请先保存当前环境。")
        if not messagebox.askyesno(
            "导出已保存的环境",
            "包含环境名、网关、设备类型、服务器 IP 和别名。请仅在可信团队内分享，不要上传到公开仓库。",
        ):
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".json", initialfile="servers.json"
        )
        if not path:
            return
        try:
            dest = Path(path).resolve()
            if cfg.DATA.resolve() in dest.parents or dest.suffix.lower() != ".json":
                raise ValueError("请另选一个本机配置目录以外的 JSON 文件")
            dest.write_text(
                json.dumps(
                    sharing.export_group(self.items[self.index]),
                    ensure_ascii=False,
                    indent=2,
                ),
                "utf8",
            )
        except (OSError, ValueError) as e:
            messagebox.showerror("未导出", str(e))

    def import_group(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            if Path(path).stat().st_size > 1024 * 1024:
                raise ValueError()
            data = json.loads(Path(path).read_text("utf-8-sig"))
            hosts = sharing.draft(data)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            return messagebox.showerror(
                "未导入", "请选择有效的环境 JSON，文件不能超过 1 MB。"
            )
        if not messagebox.askyesno(
            "导入新环境",
            "将替换当前未保存的输入。请核对网关和服务器，补填自己的账号和客户端信息后再保存。",
        ):
            return
        self.refresh(len(self.items))
        for k in ("name", "gateway"):
            self.fields[k].set(data[k])
        for k, choices in (("kind", KINDS), ("board", BOARDS)):
            self.fields[k].set(
                next(label for label, key in choices.items() if key == data[k])
            )
        self.hosts.insert("1.0", hosts)
        self.hosts.edit_reset()
        self.kind(True)

    def delete(self):
        if self.index >= len(self.items):
            return
        if len(self.items) == 1:
            return messagebox.showinfo(
                "保留一个环境", "请先添加替代环境，或按 README 完整移除。"
            )
        if cfg.groups() != self.items:
            return messagebox.showwarning("未保存", "配置已更改，请重新打开。")
        if messagebox.askyesno(
            "删除环境",
            f"确定删除「{self.items[self.index]['name']}」和本地密码配置吗？未保存的修改也会丢失。现有 VPN 连接将保留。",
            default="no",
        ):
            items = self.items.copy()
            items.pop(self.index)
            cfg.save(cfg.CONFIG, items)
            self.items = items
            self.refresh(min(self.index, len(items) - 1))

    def launch(self):
        if self.save(True):
            subprocess.Popen(runtime.command("watch"), creationflags=cfg.CWD_FLAGS)
            self.win.destroy()

    @staticmethod
    def shortcut(startup):
        import win32com.client

        shell = win32com.client.Dispatch("WScript.Shell")
        folder = Path(shell.SpecialFolders("Startup" if startup else "Desktop"))
        # Keep an existing shortcut on upgrades, including its startup preference.
        legacy = folder / "UniVPN Panel.lnk"
        return legacy if legacy.exists() else folder / "服务器 VPN.lnk"


def shortcuts(startup):
    import win32com.client

    shell = win32com.client.Dispatch("WScript.Shell")
    for boot in (False, True):
        path = Editor.shortcut(boot)
        link = shell.CreateShortcut(str(path))
        if path.exists() and Path(link.WorkingDirectory) != runtime.APP:
            if not messagebox.askyesno(
                "更新快捷方式",
                f"发现旧快捷方式 {path.name}，目录为 {link.WorkingDirectory}。是否改用当前安装目录？取消将保留该快捷方式。",
            ):
                continue
        if boot and not startup:
            if path.exists():
                path.unlink()
            continue
        command = runtime.command("watch")
        link.TargetPath = command[0]
        link.WorkingDirectory = str(runtime.APP)
        link.Arguments = subprocess.list2cmdline(
            command[1:] + (["--silent"] if boot else [])
        )
        link.IconLocation = str(cfg.ROOT / "vpn.ico") + ",0"
        link.Save()


if __name__ == "__main__":
    instance = editor_lock()
    if instance is None:
        sys.exit(0)
    root = Tk()
    root.option_add("*Font", ("Microsoft YaHei UI", 10))
    ttk.Style().theme_use("vista")
    try:
        Editor(root)
    except Exception as exc:
        messagebox.showerror(
            "无法载入本机配置", type(exc).__name__ + "，请参阅 README 的排障说明。"
        )
        raise
    root.mainloop()
