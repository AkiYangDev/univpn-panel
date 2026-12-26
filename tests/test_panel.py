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
