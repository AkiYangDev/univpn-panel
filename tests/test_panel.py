"""Use only documentation networks, in-memory fakes and a private test directory."""

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import profiles as cfg


def fixture(kind="official", number=1):
    g = dict(
        name=f"示例区域 {number}",
        kind=kind,
        exe=str(Path.cwd() / ("UniVPN.exe" if kind == "official" else kind + ".exe")),
        board="single",
        gateway=f"192.0.2.{number}:443",
        user=f"operator{number}",
        hosts=[dict(ip=f"198.51.100.{number}", alias=f"node-{number}", user="tester")],
    )
    if kind == "official":
        g.update(profile="研发网络", adapter=str(uuid.uuid4()))
    else:
        g.update(port=12000 + number, pin="a" * 64)
        cfg.set_secret(g, cfg.identity(g), "test only")
    return g


def setUpModule():
    global panel, worker, configure
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    folder = Path(tmp.name)
    for attr, value in [
        ("DATA", folder),
        ("CONFIG", folder / "profiles.json"),
        ("OFFICIAL", folder / "official"),
    ]:
        m = patch.object(cfg, attr, value)
        m.start()
        unittest.addModuleCleanup(m.stop)
    cfg.save(
        cfg.CONFIG,
        [fixture(), fixture("unispoke", 2), fixture("uvpn", 3), fixture("uvpn", 4)],
    )
    import panel, idle_worker as worker, configure


class Profiles(unittest.TestCase):
    def test_package_names(self):
        import clients

        with tempfile.TemporaryDirectory() as folder:
            for name in ["unispoke-windows-amd64.exe", "UniSpoke.exe"]:
                exe = Path(folder) / name
                exe.touch()
                self.assertEqual(
                    clients.client(dict(kind="unispoke", exe=str(exe))), exe
                )
                self.assertRaises(
                    RuntimeError, clients.client, dict(kind="uvpn", exe=str(exe))
                )

    def test_profile_names(self):
        (cfg.OFFICIAL / "config").mkdir(parents=True, exist_ok=True)
        data = "[Connection]\nGatewayAddress = 192.0.2.5\nGatewayPort = 443\n"
        (cfg.OFFICIAL / "config" / "华北 测试.ini").write_text(data, "gb18030")
        self.assertEqual(cfg.match_site("192.0.2.5:443", "", cfg.sites()), "华北 测试")
        (cfg.OFFICIAL / "config" / "test.ini").write_text(data, "utf-8-sig")
        self.assertRaises(ValueError, cfg.match_site, "192.0.2.5:443", "", cfg.sites())
        self.assertEqual(cfg.match_site("192.0.2.5:443", "test", cfg.sites()), "test")
        self.assertRaises(
            ValueError, cfg.match_site, "192.0.2.6:443", "test", cfg.sites()
        )

    def test_profile_validation(self):
        a = fixture()
        self.assertEqual(cfg.validate([a]), [a])
        for k, v in [
            ("name", "<tag>"),
            ("gateway", "0.0.0.0:443"),
            ("hosts", []),
            ("secret", "unexpected"),
        ]:
            with self.subTest(k=k):
                self.assertRaises(ValueError, cfg.validate, [dict(a, **{k: v})])
        b = fixture("uvpn", 2)
        c = fixture("unispoke", 3)
        c["port"] = b["port"]
        self.assertRaises(ValueError, cfg.validate, [b, c])

    def test_secret_binding(self):
        g = fixture("uvpn")
        self.assertNotIn("test only", json.dumps(g))
        self.assertEqual(cfg.unseal(g["secret"], cfg.identity(g)), b"test only")
        for x in [dict(g, user="different"), dict(g, gateway="192.0.2.3:443")]:
            with self.assertRaises(Exception):
                cfg.unseal(g["secret"], cfg.identity(x))
        h = g["hosts"][0]
        self.assertNotEqual(cfg.identity(g, h), cfg.identity(g, dict(h, user="other")))

    def test_ssh_rebinding(self):
        h = dict(ip="192.0.2.21", user="tester", secret="opaque")
        self.assertNotIn(
            "secret", configure.parse_hosts("192.0.2.21 node somebody", [h])[0]
        )
        self.assertIn(
            "secret", configure.parse_hosts("192.0.2.21 renamed tester", [h])[0]
        )

    def test_editor_line_errors(self):
        for bad in ["not-an-address", "192.0.2.21", "192.0.2.22 a b c"]:
            with self.subTest(row=bad), self.assertRaisesRegex(ValueError, "第 3 行"):
                configure.parse_hosts("192.0.2.21\n\n" + bad, [])

    def test_route_choices(self):
        hosts = configure.parse_hosts("192.0.2.21\n192.0.2.22", [])
        for routes, expected in [
            ([4, 4], "test"),
            ([0, 0], None),
            ([4, 7], None),
            ([4, 0], None),
        ]:
            with (
                self.subTest(routes=routes),
                patch.object(cfg, "best", side_effect=routes),
                patch.object(cfg, "interface", side_effect=[4, 7]),
            ):
                rows, label = configure.route_report(
                    hosts, {"test": "one", "other": "two"}
                )
                self.assertEqual(len(rows), 2)
                self.assertEqual(label, expected)

    def test_editor_official(self):
        g = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "UniVPN.exe"
            exe.touch()
            g["exe"] = str(exe)
            fake = Mock()
            fake.items = []
            fake.index = 0
            fake.adapters = {"virtual": g["adapter"]}
            fake.hosts.get.return_value = "198.51.100.1 demo tester"
            fake.fields = {
                k: Mock()
                for k in (
                    "name",
                    "kind",
                    "gateway",
                    "profile",
                    "exe",
                    "adapter",
                    "user",
                    "board",
                )
            }
            for k in fake.fields:
                fake.fields[k].get.return_value = {
                    "kind": "官方 UniVPN",
                    "board": "仅检查连接",
                    "adapter": "virtual",
                    "profile": "",
                }.get(k, g[k])
            with patch.object(cfg, "sites", return_value={"随便命名": g["gateway"]}):
                profile = configure.Editor.form(fake)
            self.assertEqual(profile["profile"], "随便命名")
            self.assertNotIn("secret", profile)
            self.assertEqual(profile["user"], g["user"])

    def test_access_token_not_in_state(self):
        out = json.dumps(panel.api("state", {}))
        for value in [panel.token, "operator2", "test only", panel.GROUPS[1]["secret"]]:
            self.assertNotIn(value, out)
        self.assertEqual(len(panel.snapshot()), 4)

    def test_client_argv(self):
        import clients

        for g in panel.GROUPS[1:]:
            proc = Mock(pid=os.getpid())
            with (
                patch.object(clients, "client", return_value=Path(g["exe"])),
                patch.object(clients.subprocess, "Popen", return_value=proc) as pop,
            ):
                clients.spawn(g)
                self.assertNotIn("test only", str(pop.call_args.args))
                if g["kind"] == "uvpn":
                    proc.stdin.write.assert_called_once_with(b"test only\n")
                    self.assertIn("-otp-stdin", pop.call_args.args[0])
                else:
                    self.assertNotIn("-insecure", pop.call_args.args[0])
                    self.assertEqual(
                        pop.call_args.kwargs["env"]["UNISPOKE_PASSWORD"], "test only"
                    )


class Health(unittest.TestCase):
    def setUp(self):
        panel.settings = dict(auto=[False] * 4, last=[0] * 4)
        panel.state = [panel.node(i) for i in panel.IDS]
        panel.pending.clear()
        self.enterContext(patch.object(panel, "notify"))
        self.enterContext(patch.object(panel, "tcp", return_value=[]))

    def test_armed_only_after_three_scheduled_probes(self):
        with patch.object(panel, "start") as run:
            for _ in range(5):
                panel.observe(1, "已断开", False, [None], 0, True)
            run.assert_not_called()
            panel.api("toggle", {"id": 1})
            for _ in range(4):
                panel.observe(1, "已断开", False, [None], 0, False)
            for _ in range(2):
                panel.observe(1, "已断开", False, [None], 0, True)
            run.assert_not_called()
            panel.observe(1, "已断开", False, [None], 0, True)
            run.assert_called_once_with(1, True)

    def test_unrelated_gateway_socket(self):
        pool = Mock()
        pool.map.return_value = []
        for i in (0, 1):
            with (
                patch.object(panel, "bound", return_value=[42]),
                patch.object(panel, "owned", return_value=False),
            ):
                phase, online, values, _ = panel.check(i, [], pool)
                self.assertFalse(online)
                self.assertEqual((phase, values), ("已断开", [None]))

    def test_proxy_ssh_without_persistent_gateway_socket(self):
        pool = Mock()
        pool.map.return_value = [14]
        with (
            patch.object(panel, "owner", return_value=12),
            patch.object(panel, "owned", return_value=True),
        ):
            phase, online, values, _ = panel.check(1, [], pool)
            self.assertEqual((phase, online, values), ("全部可达", True, [14]))

    def test_scan_coalesces_requests(self):
        with (
            patch.object(panel, "scanning", True),
            patch.object(panel, "requests", set()),
            patch.object(panel, "wake") as wake,
        ):
            for invalid in [None, True, -1, 4, "1"]:
                self.assertFalse(panel.api("scan", {"id": invalid})["ok"])
            wake.set.assert_not_called()
            for i in (1, 1, 3):
                self.assertTrue(panel.api("scan", {"id": i})["ok"])
            self.assertEqual(panel.requests, {1, 3})
            panel.api("scan", {})
            self.assertEqual(panel.requests, set(panel.IDS))

    def test_reconnect_explains_delay(self):
        panel.state[2].update(phase="已断开")
        panel.settings["last"][2] = 1000
        with patch.object(panel, "now", return_value=1011):
            result = panel.api("connect", dict(id=2))
            self.assertFalse(result["ok"])
            self.assertIn("49 秒", result["message"])

    def test_drop_old_inventory_on_failure(self):
        inv = Inventory()
        with patch.object(panel, "inventory", inv):
            inv.cache[(1, 0)] = {"cards": "FFFFFFFF", "at": int(panel.now())}
            inv.jobs.add((1, 0))
            panel.observe(1, "已断开", False, [None], 0, True)
            self.assertFalse(inv.cache)
            self.assertIn((1, 0), inv.dropped)

    def test_guard(self):
        for i in panel.IDS:
            n = panel.state[i]
            n.update(auto=True, phase="SSH 超时", fail=3, active=1)
            self.assertFalse(panel.eligible(n, panel.now()))
            n.update(active=0, link=True)
            self.assertEqual(panel.eligible(n, panel.now()), i != 0)

    def test_official_wrong_route(self):
        with (
            patch.object(cfg, "interface", return_value=5),
            patch.object(cfg, "best", return_value=6),
        ):
            self.assertEqual(panel.safe_routes(0), set())

    def test_pending_otp(self):
        p = Mock()
        p.poll.return_value = None
        expiry = int(panel.now() + 50)
        panel.state[2].update(otp=True, expiry=expiry)
        panel.pending[2] = p
        for i, exp in ((0, expiry), (2, expiry - 1), (3, expiry)):
            result = panel.api("otp", dict(id=i, expiry=exp, code="1234"))
            self.assertFalse(result and result["ok"])
        p.stdin.write.assert_not_called()
        self.assertTrue(panel.api("otp", dict(id=2, expiry=expiry, code="1234"))["ok"])
        self.assertFalse(panel.submit(2, "1234"))
        self.assertNotIn("1234", panel.state[2]["msg"])

    def test_listener_not_ready(self):
        request, ready = panel.threading.Event(), panel.threading.Event()
        panel.stream(Mock(stderr=io.BytesIO(b"Verification code: ")), request, ready)
        self.assertTrue(request.is_set())
        self.assertFalse(ready.is_set())
        panel.stream(
            Mock(stderr=io.BytesIO(b"READY mixed SOCKS5/HTTP proxy ")), request, ready
        )
        self.assertTrue(ready.is_set())

    def test_hold_and_backoff(self):
        r = panel.policy(2)
        panel.health.pause(r, "confirmation")
        self.assertFalse(panel.health.ready(r, 95000, 0))
        panel.health.sample(r, 99000, True, True)
        for wait in (60, 120, 300, 600, 600):
            panel.health.defer(r, 100000, "preflight")
            self.assertFalse(panel.health.ready(r, 100000 + wait - 1, 0))
            self.assertTrue(panel.health.ready(r, 100000 + wait, 0))

    def test_no_kill_wrong_owner(self):
        with (
            patch.object(panel, "owner", return_value=1),
            patch.object(panel, "owned", return_value=False),
            patch.object(panel.psutil, "Process") as p,
        ):
            self.assertRaises(RuntimeError, panel.clear_stale, 2)
            p.assert_not_called()

    @patch("idle.threading.Thread")
    def test_no_worker_when_disabled_or_missing_user(self, thread):
        nodes = [
            dict(panel.node(i), link=True, at=panel.now(), inventory=i == 1)
            for i in range(2)
        ]
        for n in nodes:
            n["hosts"][0]["ms"] = 10
        inv = Inventory(configured={(0, 0)})
        rows = inv.view(nodes, "view")["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["error"], "缺 SSH 用户名")
        self.assertEqual(rows[0]["id"], 1)
        thread.assert_not_called()

    def test_idle_disabled(self):
        with (
            patch.object(worker, "query") as query,
            patch.dict(panel.GROUPS[2], board="off"),
        ):
            self.assertIn("error", worker.sample((2, 0)))
            query.assert_not_called()


import unittest
import time
from idle import Inventory


def parse(text, index):
    from idle_worker import parse as decode

    return decode(text, "dual" if index == 0 else "single")


def board(group):
    out = []
    for i in range(8):
        if group == 0:
            for j in range(2):
                out += [
                    f"| {i} Ascend910 | OK | - 40 0 / 0 |",
                    f"| {j} {i * 2 + j} | 0000:99:00.0 | 0 0 / 0 3200 / 65536 |",
                ]
        else:
            out += [
                f"| {i} | Ascend950DT | OK | 500 |",
                "| | | NA | 0 0 / 0 4800 / 98304 |",
            ]
    return "\n".join(
        out
        + ["| NPU Chip | Process id | Process name |"]
        + [f"| No running processes found in NPU {n} |" for n in range(8)]
    )


class Cases(unittest.TestCase):
    def test_full(self):
        for i in range(3):
            self.assertEqual(parse(board(i), i), "F" * 8)

    def test_busy_die(self):
        a = board(0).replace(
            "| No running processes found in NPU 3 |", "| 3 1 | 1000 | python | 1 |"
        )
        self.assertEqual(parse(a, 0), "FFFBFFFF")

    def test_idle_util_does_not_override_process(self):
        a = board(1).replace(
            "| No running processes found in NPU 2 |", "| 2 | 100 | | 1 | NA |"
        )
        self.assertEqual(parse(a, 1), "FFBFFFFF")

    def test_health(self):
        self.assertEqual(parse(board(1).replace("OK", "Alarm", 1), 1), "!FFFFFFF")
        self.assertEqual(
            parse(board(0).replace("0 0 / 0 3200", "99 0 / 0 3200", 1), 0), "BFFFFFFF"
        )

    def test_incomplete(self):
        self.assertRaises(ValueError, parse, "", 0)
        self.assertEqual(parse(board(0).replace("1 1 |", "0 0 |", 1), 0), "?FFFFFFF")
        self.assertEqual(parse(board(2).rsplit("\n", 1)[0], 2), "FFFFFFF?")

    @patch("idle.threading.Thread")
    def test_cache(self, thread):
        inv = Inventory()
        n = dict(
            at=time.time(),
            busy=False,
            link=True,
            hosts=[dict(ip="ip", alias="a", ms=30)],
        )
        inv.view([n], "poll")
        thread.assert_not_called()
        inv.cache[(0, 0)] = dict(cards="FFFFFFFF", at=int(time.time()))
        inv.view([n], "refresh")
        thread.assert_not_called()
        inv.cache[(0, 0)]["at"] -= 320
        self.assertNotIn("cards", inv.view([n], "poll")["rows"][0])
        thread.assert_not_called()
        inv.view([n], "view")
        inv.view([n], "refresh")
        thread.assert_called_once()
        self.assertIsNone(inv.view([n], "refresh", -1))
        n["link"] = False
        self.assertNotIn("cards", inv.view([n], "poll")["rows"][0])


class DesktopFeatures(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.object(panel, "state", [panel.node(i) for i in panel.IDS])
        )
        self.enterContext(patch.object(panel, "alerts", {}))

    def test_team_template(self):
        import sharing

        g = fixture("uvpn")
        g["hosts"][0]["secret"] = "example"
        data = sharing.export_group(g)
        self.assertEqual(sharing.draft(data), "198.51.100.1 node-1")
        for forbidden in ["secret", "user", "port", "pin", "exe", "adapter", "profile"]:
            self.assertNotIn(forbidden, json.dumps(data))
        with self.assertRaises(ValueError):
            sharing.draft(dict(data, exe="anything"))

    def test_generated_config(self):
        import sshbridge

        a, b = fixture("uvpn", 1), fixture("unispoke", 2)
        b["hosts"][0]["alias"] = a["hosts"][0]["alias"]
        aliases = sshbridge.generate([a, b])
        self.assertNotEqual(aliases[0, 0], aliases[1, 0])
        text = (cfg.DATA / "ssh_config").read_text()
        self.assertIn("ProxyCommand", text)
        self.assertNotIn(a["secret"], text)
        a["hosts"][0]["user"] = "bad\nInclude other"
        self.assertFalse(sshbridge.generate([a]))

    def test_ssh_launch_guards(self):
        with (
            patch.object(panel, "aliases", {(0, 0): "vpn-node"}),
            patch.object(panel.sshbridge, "terminal") as launch,
        ):
            self.assertFalse(panel.api("ssh", dict(id=0, host=0))["ok"])
            panel.state[0].update(link=True, at=int(panel.now()))
            panel.state[0]["hosts"][0]["ms"] = 13
            for delta in (-121, 600):
                panel.state[0]["at"] = int(panel.now()) + delta
                self.assertFalse(panel.api("ssh", dict(id=0, host=0))["ok"])
            panel.state[0]["at"] = int(panel.now())
            for j in (-1, True, "0"):
                self.assertFalse(panel.api("ssh", dict(id=0, host=j))["ok"])
            self.assertTrue(panel.api("ssh", dict(id=0, host=0))["ok"])
            launch.assert_called_once_with("vpn-node")

    def test_history(self):
        import quality

        path = cfg.DATA / "trial.db"
        t = 2000000
        quality.store(path, "one", t - 90000, [100], 0)
        quality.store(path, "one", t - 50, [None, -1], 0)
        quality.store(path, "one", t, [30, 10], t - 50)
        day = quality.history(path, "one", t, 1)
        self.assertEqual(day["restored"], [[t, 50]])
        self.assertEqual(day["incidents"], 1)
        self.assertEqual(day["buckets"][-1]["ms"], 20)
        self.assertEqual(
            sum(b["count"] for b in quality.history(path, "one", t, 7)["buckets"]), 3
        )
        self.assertEqual(sum(b["count"] for b in day["buckets"]), 2)

    def test_watch_once(self):
        with patch.object(panel, "save"):
            panel.alert_due[panel.keys[1]] = time.time() + 300
            self.assertTrue(panel.api("alert", dict(id=1, threshold=4))["ok"])
            self.assertNotIn(panel.keys[1], panel.alert_due)
            self.assertEqual(panel.snapshot()[1]["threshold"], 4)
            self.assertTrue(panel.api("alert", dict(id=1, threshold=0))["ok"])
            self.assertFalse(panel.alerts)
        rows = [dict(id=1, ip="192.0.2.8", cards="FFFFBBBB")]
        self.assertIsNone(panel.check_capacity(1, 5, rows))
        self.assertEqual(panel.check_capacity(1, 4, rows), ("192.0.2.8", 4))
        rows[0]["pending"] = True
        self.assertIsNone(panel.check_capacity(1, 4, rows))
        self.assertRaises(ValueError, panel.api, "idle", dict(mode="watch"))

    def test_resume(self):
        with (
            patch.object(panel, "requests", set()),
            patch.object(panel, "wake") as wake,
        ):
            panel.network_changed()
            self.assertEqual(panel.requests, set(panel.IDS))
            wake.set.assert_called_once()

    def test_diagnostics(self):
        with patch.object(panel, "network_signature", return_value=()):
            self.assertIn("IPv4", panel.diagnose(1))
        with (
            patch.object(panel, "network_signature", return_value=("local",)),
            patch.object(panel.cfg, "best", return_value=3),
            patch.object(panel, "tcp", return_value=[]),
            patch.object(panel, "owner", return_value=88),
            patch.object(panel, "owned", return_value=False),
        ):
            self.assertIn("占用", panel.diagnose(1))

    def test_tray_recovery(self):
        import tray

        with (
            patch.object(tray.gui, "WNDCLASS"),
            patch.object(tray.gui, "TrackPopupMenu", return_value=10),
            patch.object(tray.gui, "SetForegroundWindow"),
            patch.object(tray.gui, "GetCursorPos", return_value=(0, 0)),
            patch.object(tray.gui, "PostMessage"),
            patch.object(tray.gui, "CreateWindow", return_value=10),
            patch.object(tray.gui, "RegisterClass", return_value=6) as register,
            patch.object(tray.gui, "UnregisterClass"),
            patch.object(tray.gui, "DestroyWindow"),
            patch.object(tray.gui, "Shell_NotifyIcon"),
        ):
            action = Mock(return_value={"ok": True})
            stop = Mock()
            tray.run(Mock(), panel.tray_state, action, Mock(), stop)
            callback = register.call_args.args[0].lpfnWndProc[tray.c.WM_APP + 8]
            callback(10, 0, 0, tray.c.WM_RBUTTONUP)
            action.assert_called_once_with("connect", {"id": 0})


class ResourceTests(unittest.TestCase):
    def test_host_metrics(self):
        import metrics

        d = metrics.host(
            "cpu 100 0 50 700 0 0 0 0\nMemTotal: 102400\nMemAvailable: 25600\nroot 204800 102400 102400\ncpu 110 0 60 780 0 0 0 0\n"
        )
        self.assertEqual(d, dict(cpu=20.0, ram=[75, 100], disk=[200, 100, 100]))

    def test_hbm(self):
        import metrics

        d = metrics.devices(board(0).replace("- 40 0 / 0", "123.5 45 0 / 0"), "dual")[0]
        self.assertEqual(
            d, dict(util=0, temp=45, watts=123.5, used=6400, total=131072, free=124672)
        )
        m = metrics.devices(board(1), "single")[0]
        self.assertEqual(m["free"], 93504)
        self.assertNotIn("temp", m)

    def test_same_cards_and_hbm_over_ten_minutes(self):
        import metrics

        def frame(prev, t, cards, free=65536):
            return metrics.add_sample(
                prev, dict(cards=cards, devices=[dict(free=free)] * 8), t
            )

        a = frame(None, 1000, "FFBBBBBB")
        b = frame(a, 1300, "BFFBBBBB")
        self.assertEqual(metrics.matching(b, 10, 60), [])
        c = frame(b, 1600, "FFBBBBBB")
        self.assertEqual(metrics.matching(c, 10, 60), [1])
        self.assertEqual(metrics.matching(c, 10, 65), [])
        self.assertEqual(metrics.matching(frame(c, 1961, "FFFFFFFF"), 10, 1), [])
        self.assertEqual(metrics.matching(frame(c, 1900, "FFFFFFFF", 1024), 10, 60), [])
        self.assertEqual(
            metrics.matching(metrics.add_sample(c, dict(error="missing"), 1800), 10, 1),
            [],
        )
        self.assertIsNone(panel.rule(dict(threshold=1, minutes=-1)))
        self.assertIsNone(panel.rule(dict(threshold=1, minimum=True)))

    def test_coexist(self):
        import coexist

        text = coexist.analyse(
            7,
            "http=localhost:12001",
            "https://example.org/univpn.pac",
            {12001},
            set(),
            True,
            "Clash TUN",
            2,
            False,
        )
        for phrase in ("未发现", "共用", "PAC", "分流", "2 台"):
            self.assertIn(phrase, text)
        self.assertNotIn("example.org", text)
        self.assertNotIn(
            "冲突", coexist.analyse(1, "", "", set(), set(), True, "LAN", 0, False)
        )

    def test_session_restores_only_after_authentication(self):
        import session

        for code, auth in [(0, True), (1, True), (255, False), (4294967295, False)]:
            launch = Mock(return_value=(code, auth))
            self.assertEqual(
                session.run("a" * 64, lambda k: ("vpn-node", True, 100), launch), code
            )
            launch.assert_called_once()
        for code in (255, 4294967295):
            launch = Mock(side_effect=[(code, True), (0, True)])
            read = Mock(
                side_effect=[
                    ("vpn-node", True, 100),
                    ("vpn-node", False, 101),
                    ("vpn-node", False, 103),
                    ("vpn-node", True, 104),
                ]
            )
            with patch("builtins.print"):
                session.run("a" * 64, read, launch, Mock(), lambda: 105)
            cmds = [c.args[0][-1] for c in launch.call_args_list]
            self.assertIn("new-session", cmds[0])
            self.assertIn("attach-session", cmds[1])
            self.assertEqual(cmds[0].split()[-1], cmds[1].split()[-1])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.node = dict(
            at=int(time.time()),
            link=True,
            busy=False,
            hosts=[dict(ip="192.0.2.1", alias="one", ms=10)],
        )
        self.inv = Inventory()
        self.job = (0, 0)

    def run_worker(self, result):
        inv = self.inv
        inv.busy = True
        inv.jobs.add(self.job)
        inv.until = time.monotonic() + 150
        proc = Mock()
        proc.stdout = io.BytesIO(json.dumps([self.job, result]).encode())
        with (
            patch("idle.subprocess.Popen", return_value=proc),
            patch("idle.runtime.command"),
        ):
            inv.collect([self.job])
        return proc

    def test_reminder_does_not_extend_foreground_queries(self):
        self.run_worker(dict(cards="FFFFFFFF"))
        self.assertEqual(self.inv.until, 0)
        self.inv.view([self.node], "watch", 0)
        self.inv.view([self.node], "poll", 0)
        self.assertEqual(self.inv.until, 0)
        self.inv.view([self.node], "poll")
        self.assertGreater(self.inv.until, time.monotonic())

    def test_auth_pause_survives_outage_and_resumes_only_on_manual_check(self):
        for reason in ("认证失败", "主机密钥变化", "未核对密钥"):
            self.run_worker(dict(error=reason))
            self.inv.invalidate(self.job)
            with patch("idle.threading.Thread") as thread:
                for mode in ("view", "monitor", "watch", "poll"):
                    row = self.inv.view([self.node], mode)["rows"][0]
                    self.assertEqual(row.get("error"), reason)
                thread.assert_not_called()
                stamp = self.inv.blocked[self.job]["at"]
                with patch("idle.time.time", return_value=stamp + 59):
                    self.inv.view([self.node], "refresh")
                    thread.assert_not_called()
                with patch("idle.time.time", return_value=stamp + 60):
                    self.inv.view([self.node], "refresh")
                    thread.assert_called_once()
            self.run_worker(dict(cards="FFFFFFFF"))
            self.assertNotIn(self.job, self.inv.blocked)

    def test_broken_worker_pipe_releases_inventory(self):
        inv = self.inv
        inv.busy = True
        inv.jobs = {self.job}
        inv.until = time.monotonic() + 30
        proc = Mock()
        proc.stdin.write.side_effect = BrokenPipeError
        proc.stdin.close.side_effect = BrokenPipeError
        with (
            patch("idle.subprocess.Popen", return_value=proc),
            patch("idle.runtime.command"),
        ):
            inv.collect([self.job])
        self.assertFalse(inv.busy)
        self.assertFalse(inv.jobs)
        self.assertEqual(inv.cache[self.job]["error"], "采集器异常")
        proc.stdout.close.assert_called_once()
        with patch("idle.threading.Thread") as thread:
            inv.cache[self.job]["at"] -= 61
            inv.view([self.node], "refresh")
            thread.assert_called_once()

    def test_worker_start_failure_releases_inventory(self):
        with patch("idle.threading.Thread.start", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.inv.view([self.node], "view")
        self.assertFalse(self.inv.busy)
        self.assertFalse(self.inv.jobs)

    def test_snapshot_status_and_limit(self):
        for code, exc in [(124, TimeoutError), (1, RuntimeError), (127, RuntimeError)]:
            out = Mock()
            out.read.return_value = b"partial"
            out.channel.recv_exit_status.return_value = code
            self.assertRaises(exc, worker.read_snapshot, out)
        out = Mock()
        out.read.return_value = b"x" * 65537
        self.assertRaises(ValueError, worker.read_snapshot, out)
        out.channel.recv_exit_status.assert_not_called()
        out.read.return_value = b"x" * 65536
        out.channel.recv_exit_status.return_value = 0
        self.assertEqual(len(worker.read_snapshot(out)), 65536)

    def test_snapshot_command_preserves_failure(self):
        import shutil, subprocess, metrics

        git = shutil.which("git")
        bash = Path(git).parent.parent / "bin/bash.exe" if git else None
        if not bash or not bash.exists():
            self.skipTest("requires Git Bash")
        for code in (1, 124):
            # Replace the remote command with a local function that only returns a status.
            text = "timeout() { return " + str(code) + "; }\n" + metrics.COMMAND
            result = subprocess.run([bash, "-c", text], capture_output=True, timeout=8)
            self.assertEqual(result.returncode, code)
            self.assertNotIn(b"__HOST__", result.stdout)

    def test_invalidated_queue_does_not_dial(self):
        self.inv.dropped.add(self.job)
        proc = self.run_worker({})
        proc.stdin.write.assert_not_called()
        self.assertFalse(self.inv.cache)

    def test_failed_sample_breaks_window(self):
        import metrics

        row = metrics.add_sample(None, dict(cards="FFFFFFFF"), 100)
        row = metrics.add_sample(row, dict(cards="FFFFFFFF", error="查询失败"), 400)
        row = metrics.add_sample(row, dict(cards="FFFFFFFF"), 700)
        self.assertFalse(metrics.matching(row, 10, 0))

    def test_resume_waits_for_local_panel_without_replaying_ssh(self):
        import session

        read = Mock(
            side_effect=[
                TimeoutError(),
                ConnectionRefusedError(),
                ("vpn-node", True, 105),
            ]
        )
        launch = Mock(return_value=(0, True))
        sleep = Mock()
        with patch("builtins.print"):
            self.assertEqual(session.run("a" * 64, read, launch, sleep), 0)
        self.assertEqual(sleep.call_count, 2)
        launch.assert_called_once()

    def test_changed_panel_credentials_do_not_retry(self):
        import session, urllib.error

        read = Mock(
            side_effect=urllib.error.HTTPError("local", 403, "denied", {}, None)
        )
        self.addCleanup(read.side_effect.close)
        launch = Mock()
        self.assertRaises(
            urllib.error.HTTPError, session.run, "b" * 64, read, launch, Mock()
        )
        read.assert_called_once()
        launch.assert_not_called()


class EditorFlow(unittest.TestCase):
    def test_unsaved_switch_and_close(self):
        window = configure.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        with (
            patch.object(cfg, "adapters", return_value={}),
            patch.object(
                configure.Editor, "shortcut", return_value=cfg.DATA / "no-link"
            ),
        ):
            editor = configure.Editor(window)
        pick = editor.widgets["pick"][1]
        with patch.object(configure.messagebox, "askyesno", return_value=False) as ask:
            self.assertTrue(editor.can_leave())
            self.assertFalse(editor.verify_login.get())
            editor.verify_login.set(True)
            self.assertFalse(editor.can_leave())
            editor.verify_login.set(False)
            editor.fields["password"].set("example")
            self.assertFalse(editor.can_leave())
            editor.fields["password"].set("")
            editor.hosts.insert("end", " unsaved-draft")
            pick.current(1)
            editor.load(True)
            self.assertEqual(pick.current(), 0)
            self.assertIn(" unsaved-draft", editor.hosts.get("1.0", "end"))
            editor.new()
            self.assertEqual(editor.index, 0)
            editor.close()
            self.assertTrue(window.winfo_exists())
            ask.return_value = True
            pick.current(1)
            editor.load(True)
            self.assertEqual(editor.index, 1)
            self.assertNotIn(" unsaved-draft", editor.hosts.get("1.0", "end"))
            self.assertTrue(editor.can_leave())
            self.assertFalse(editor.verify_login.get())
            from tkinter import TclError

            self.assertRaises(TclError, editor.hosts.edit_undo)

    def test_editor_singleton(self):
        first = configure.editor_lock()
        self.assertIsNotNone(first)
        try:
            with patch.object(
                configure, "activate_editor", return_value=True
            ) as activate:
                self.assertIsNone(configure.editor_lock())
                activate.assert_called_once_with(os.getpid())
        finally:
            first.close()
        with configure.editor_lock() as third:
            self.assertFalse(third.closed)


class ProxyChecks(unittest.TestCase):
    def test_process_identity(self):
        import clients

        g = panel.GROUPS[1]
        exe = Path(g["exe"])
        record = Mock()
        pid = 42
        with (
            patch.object(clients, "client", return_value=exe),
            patch.object(clients, "ownership_path", return_value=record),
            patch.object(clients.psutil, "Process") as proc,
        ):
            proc.return_value.exe.return_value = str(exe)
            proc.return_value.create_time.return_value = 12.0
            key = cfg.tunnel_key(g)
            record.read_text.return_value = json.dumps([pid, 12.0, key])
            self.assertTrue(clients.owned(g, pid))
            for bad in ([pid, 11.0, key], [43, 12.0, key], [pid, 12.0, "other"], {}):
                record.read_text.return_value = json.dumps(bad)
                self.assertFalse(clients.owned(g, pid))
            record.read_text.return_value = json.dumps([pid, 12.0, key])
            proc.return_value.exe.return_value = str(exe.with_name("other.exe"))
            self.assertFalse(clients.owned(g, pid))

    def test_connected_proxy_without_ssh(self):
        with (
            patch.object(panel, "network_signature", return_value=("local",)),
            patch.object(panel.cfg, "best", return_value=3),
            patch.object(panel, "tcp", return_value=[]),
            patch.object(panel, "owner", return_value=88),
            patch.object(panel, "bound", return_value=[88]),
            patch.object(panel, "owned", return_value=True),
            patch.object(panel, "state", [panel.node(i) for i in panel.IDS]),
        ):
            self.assertIn("代理与网关已有连接", panel.diagnose(1))


class NetworkStability(unittest.TestCase):
    def setUp(self):
        for key, val in dict(
            settings=dict(auto=[True] * 4, last=[0] * 4),
            checks={},
            pending={},
            quiet_until=0,
            shared=False,
            requests=set(),
            wake=Mock(),
        ).items():
            self.enterContext(patch.object(panel, key, val))
        self.enterContext(
            patch.object(panel, "state", [panel.node(i) for i in panel.IDS])
        )
        for key in (
            "notify",
            "persist",
            "log",
            "tcp",
            "wifi_evidence",
            "start",
        ):
            self.enterContext(patch.object(panel, key))
        panel.tcp.return_value = []
        panel.wifi_evidence.return_value = False
        self.enterContext(patch.object(panel.quality, "store"))
        self.enterContext(
            patch.object(panel, "path_detail", return_value="本机代理未监听")
        )
        self.probe = self.enterContext(patch.object(panel, "check"))
        self.gate = self.enterContext(
            patch.object(panel, "gateway_status", return_value="网关端口可达")
        )
        self.down = ("已断开", False, [None], 0)
        self.up = ("全部可达", True, [30], 0)

    def test_fast_checks_do_not_increase_failure_count(self):
        self.probe.return_value = self.down
        panel.scan([1])
        t = panel.checks[1][0]
        self.assertFalse(panel.due_checks(t - 1))
        self.assertEqual(panel.due_checks(t), {1})
        panel.scan([1], False)
        self.assertEqual(panel.state[1]["fail"], 1)
        self.assertEqual(panel.due_checks(t + 15), {1})
        self.probe.return_value = self.up
        panel.scan([1], False)
        self.assertNotIn(1, panel.checks)
        self.assertEqual(panel.state[1]["fail"], 0)
        panel.start.assert_not_called()
        self.assertFalse(panel.policy(1)["since"])

    def test_simultaneous_loss_and_return(self):
        for n in panel.state:
            n["fail"] = 2
        panel.wifi_evidence.return_value = True
        self.probe.return_value = self.down
        panel.scan()
        self.assertTrue(panel.shared)
        self.assertGreater(panel.quiet_until, time.monotonic())
        self.assertTrue(any("8003" in c.args[1] for c in panel.log.call_args_list))
        panel.start.assert_not_called()
        self.probe.return_value = self.up
        panel.scan(scheduled=False)
        self.assertFalse(panel.shared)
        self.assertFalse(panel.checks)
        self.assertTrue(all(n["fail"] == 0 for n in panel.state))

    def test_shared_failure_protects_link_only_while_needed(self):
        self.probe.return_value = ("SSH 超时", True, [-1], 0)
        panel.scan([1, 2])
        panel.quiet_until = 0
        panel.scan([1])
        panel.scan([1])
        self.assertTrue(panel.shared)
        panel.start.assert_not_called()
        self.probe.return_value = self.up
        panel.scan([2], scheduled=False)
        self.assertFalse(panel.shared)
        self.probe.return_value = self.down
        panel.scan([1])
        panel.start.assert_called_once_with(1, True)

    def test_failed_gateway_does_not_login(self):
        self.probe.return_value = self.down
        self.gate.return_value = "网关端口未响应"
        for _ in range(5):
            panel.scan([1])
        panel.start.assert_not_called()
        self.gate.return_value = "网关端口可达"
        panel.scan([1])
        panel.start.assert_called_once_with(1, True)

    def test_resume_rechecks_and_pauses(self):
        panel.network_changed()
        self.assertGreater(panel.quiet_until, time.monotonic())
        self.assertEqual(panel.requests, set(panel.IDS))
        self.probe.return_value = self.down
        panel.state[2]["fail"] = 2
        panel.scan([2])
        panel.start.assert_not_called()

    def test_no_probe_while_mfa(self):
        panel.state[2].update(busy=True, otp=True)
        panel.scan([2])
        self.probe.assert_not_called()
        panel.start.assert_not_called()

    def test_code_reminder_does_not_resubmit(self):
        p = Mock()
        p.poll.return_value = None
        panel.pending[2] = p
        panel.state[2].update(otp=True, expiry=200)
        with (
            patch.object(panel, "now", side_effect=[100, 101, 140, 141, 180, 181, 200]),
            patch.object(panel.time, "sleep"),
            patch.object(panel.tray, "otp_notice", return_value=True) as notice,
            patch.object(panel.tray, "clear_notice") as end,
        ):
            panel.wait_for_code(2, p)
        self.assertEqual([c.args[1] for c in notice.call_args_list], [100, 60, 20])
        p.stdin.write.assert_not_called()
        panel.notify.assert_not_called()
        end.assert_called_once()

    def test_active_socket_prevents_termination(self):
        with (
            patch.object(panel, "owner", return_value=34),
            patch.object(panel, "owned", return_value=True),
            patch.object(panel, "active", return_value=1),
            patch.object(panel.psutil, "Process") as proc,
        ):
            self.assertRaises(panel.RetryLater, panel.clear_stale, 1, True)
            proc.return_value.terminate.assert_not_called()


class AccessTests(unittest.TestCase):
    def test_verify_opt_in(self):
        import login_guard

        g = fixture("uvpn", 11)
        g["hosts"][0]["secret"] = "mock"
        self.assertFalse(login_guard.Monitor([g]).keys)
        g["verify_login"] = True
        self.assertIn((0, 0), login_guard.Monitor([g]).keys)
        import sharing

        self.assertNotIn("verify_login", sharing.export_group(g))
        g["verify_login"] = "false"
        with self.assertRaises(ValueError):
            cfg.validate([g])

    def test_waiting_inventory_keeps_request(self):
        with (
            patch.object(panel.monitor, "active", (1, 0)),
            patch.object(panel.inventory, "view", return_value={"rows": []}) as view,
        ):
            reply = panel.api("idle", {"mode": "refresh", "id": 1})
            self.assertTrue(reply["waiting_login"])
            self.assertTrue(reply["busy"])
            view.assert_called_once_with(panel.state, "poll", 1)

    def test_sync_config_roundtrip(self):
        import sshbridge

        groups = [fixture("uvpn", 11), fixture("unispoke", 12)]
        aliases, _ = sshbridge.sync(groups)
        default = (cfg.DATA / "ssh_config").read_text("utf8")
        self.assertIn("Host vpn-node-11\n", default)
        self.assertNotIn("Host vpn-node-11 198.", default)
        path = cfg.DATA / "ssh_config_full"
        text = path.read_text("utf8")
        self.assertIn("Host vpn-node-11 198.51.100.11 node-11", text)
        self.assertIn("ProxyCommand", text)
        self.assertNotIn("StrictHostKeyChecking no", text)
        self.assertFalse(sshbridge.sync(groups)[1])
        path.write_text("bad", "utf8")
        self.assertTrue(sshbridge.sync(groups)[1])
        self.assertEqual(path.read_text("utf8"), text)
        groups[1]["hosts"][0]["ip"] = groups[0]["hosts"][0]["ip"]
        sshbridge.sync(groups)
        self.assertNotIn(" 198.51.100.11 ", path.read_text("utf8"))
        self.assertIn('"ambiguous"', path.read_text("utf8"))

    def test_logged_in_slow_command_is_not_auth_failure(self):
        import ssh_access

        with patch.object(ssh_access, "login") as login:
            client = login.return_value.__enter__.return_value
            client.exec_command.side_effect = TimeoutError
            self.assertEqual(ssh_access.verify({}, {}), "已登录，命令超时")
            client.exec_command.assert_called_once_with("printf SSH_OK", timeout=20)

    def test_persistent_auth_pause(self):
        from login_guard import Monitor
        import idle

        g = fixture("uvpn", 13)
        g["verify_login"] = True
        h = g["hosts"][0]
        h["secret"] = "mock"
        m = Monitor([g])
        m.record((0, 0), "认证失败", 100)
        m2 = Monitor([g])
        inv = idle.Inventory()
        m2.load(inv)
        self.assertFalse(m2.due((0, 0), 86400))
        self.assertIn((0, 0), inv.blocked)
        m2.record((0, 0), "已验证", 101)
        self.assertFalse(m2.due((0, 0), 500))
        m2.dirty.add((0, 0))
        self.assertFalse(m2.due((0, 0), 200))
        self.assertTrue(m2.due((0, 0), 500))

    def test_credential_and_host_key_errors(self):
        import paramiko, ssh_access

        for exc, kind in [
            (paramiko.AuthenticationException(), "认证失败"),
            (ValueError("key"), "未核对密钥"),
            (TimeoutError(), "登录未完成"),
        ]:
            with patch.object(ssh_access, "login", side_effect=exc):
                self.assertEqual(ssh_access.verify({}, {}), kind)

    def test_stale_proxy_revalidation(self):
        # A new client arrives during the final gateway test.
        with (
            patch.object(panel, "tcp", return_value=[]),
            patch.object(panel, "owner", return_value=123),
            patch.object(panel, "owned", return_value=True),
            patch.object(panel, "active", side_effect=[0, 0, 1]),
            patch.object(panel, "probe", return_value=-1),
            patch.object(panel, "gateway_status", return_value="网关端口可达"),
            patch.object(panel, "quiet_until", 0),
            patch.object(panel, "shared", False),
            patch.object(panel.time, "sleep"),
            patch.object(panel.psutil, "Process") as proc,
        ):
            with self.assertRaises(panel.RetryLater):
                panel.clear_stale(1, True)
            proc.return_value.terminate.assert_not_called()

    def test_only_owned_stale_process(self):
        with (
            patch.object(panel, "tcp", return_value=[]),
            patch.object(panel, "owner", return_value=123),
            patch.object(panel, "owned", return_value=True),
            patch.object(panel, "active", return_value=0),
            patch.object(panel, "probe", return_value=-1),
            patch.object(panel, "gateway_status", return_value="网关端口可达"),
            patch.object(panel, "quiet_until", 0),
            patch.object(panel, "shared", False),
            patch.object(panel.time, "sleep"),
            patch.object(panel.psutil, "Process") as proc,
        ):
            panel.clear_stale(1, True)
            proc.assert_called_once_with(123)
            proc.return_value.terminate.assert_called_once()

    def test_scope_does_not_adopt_changed_process(self):
        import clients

        g = fixture("unispoke", 20)
        p = clients.ownership_path(g)
        record = [123, 100, cfg.tunnel_key(g)]
        p.write_text(json.dumps(record))
        with patch.object(clients, "owned", return_value=True):
            clients.remember_profile(g, 123)
        g["hosts"].append(dict(ip="198.51.100.101"))
        self.assertTrue(clients.same_client(g, record, p))
        self.assertFalse(clients.same_client(g, [123, 101, record[2]], p))
        g["port"] += 1
        self.assertFalse(clients.same_client(g, record, p))
