"""Deliberately small public schema. Import a draft, never executable settings."""

import profiles as cfg
import re


def export_group(g):
    return dict(
        version=1,
        name=g["name"],
        gateway=g["gateway"],
        kind=g["kind"],
        board=g["board"],
        hosts=[dict(ip=h["ip"], alias=h["alias"]) for h in g["hosts"]],
    )


def draft(data):
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "name", "gateway", "kind", "board", "hosts"}
        or data["version"] != 1
    ):
        raise ValueError("请选择本面板导出的环境文件")
    cfg.endpoint(data["gateway"])
    cfg.required(data["name"], "环境名称")
    if data["kind"] not in cfg.BINARIES or data["board"] not in (
        "off",
        "single",
        "dual",
    ):
        raise ValueError("客户端或设备类型不正确")
    if not isinstance(data["hosts"], list) or not data["hosts"]:
        raise ValueError("服务器列表为空")
    lines = []
    for h in data["hosts"]:
        if (
            not isinstance(h, dict)
            or set(h) != {"ip", "alias"}
            or not re.fullmatch(r"[\w.-]{1,48}", h["alias"])
        ):
            raise ValueError("请检查服务器列表")
        lines.append(cfg.ipv4(h["ip"]) + " " + h["alias"])
    return "\n".join(lines)
