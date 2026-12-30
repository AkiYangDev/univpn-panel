"""Shared, host-key-verified SSH transport for scheduled login and inventory checks."""

from contextlib import contextmanager
import logging
from pathlib import Path
import socket
import paramiko
import profiles as cfg

logging.getLogger("paramiko").setLevel(logging.CRITICAL)


def dial(ip, port):
    sock = socket.create_connection(("127.0.0.1", port), 6)
    try:
        with sock.makefile("rb") as stream:
            sock.sendall(bytes([5, 1, 0]))
            if stream.read(2) != bytes([5, 0]):
                raise ConnectionError
            sock.sendall(bytes([5, 1, 0, 1]) + socket.inet_aton(ip) + bytes([0, 22]))
            reply = stream.read(4)
            if reply[:2] != bytes([5, 0]) or reply[3] not in (1, 4):
                raise ConnectionError
            stream.read(6 if reply[3] == 1 else 18)
        return sock
    except Exception:
        sock.close()
        raise


@contextmanager
def login(group, h):
    ip = h["ip"]
    known = Path.home() / ".ssh" / "known_hosts"
    if not h["user"]:
        raise LookupError()
    with paramiko.SSHClient() as client:
        if not known.exists():
            raise ValueError("key")
        client.load_host_keys(str(known))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        if not client.get_host_keys().lookup(ip):
            raise ValueError("key")
        password = None
        if h.get("secret"):
            password = cfg.unseal(h["secret"], cfg.identity(group, h)).decode()
        port = group.get("port")
        with dial(ip, port) if port else socket.create_connection((ip, 22), 6) as sock:
            client.connect(
                ip,
                username=h["user"],
                password=password,
                sock=sock,
                allow_agent=password is None,
                look_for_keys=password is None,
                timeout=7,
                banner_timeout=7,
                auth_timeout=7,
            )
            yield client


def verify(group, h):
    try:
        with login(group, h) as client:
            try:
                _, out, _ = client.exec_command("printf SSH_OK", timeout=20)
                if out.read(6) != b"SSH_OK":
                    return "已登录，命令未确认"
            except TimeoutError:
                return "已登录，命令超时"
            except (OSError, EOFError, paramiko.SSHException):
                return "已登录，命令通道异常"
        return "已验证"
    except paramiko.BadHostKeyException:
        return "主机密钥变化"
    except paramiko.AuthenticationException:
        return "认证失败"
    except ValueError as exc:
        return "未核对密钥" if str(exc) == "key" else "登录配置异常"
    except (OSError, EOFError, paramiko.SSHException):
        return "登录未完成"
    except Exception:
        return "登录配置异常"
