import errno
import math
import socket
import subprocess


def probe_icmp(address: str, timeout: float, *, interface: str | None = None) -> bool:
    command = ["ping", "-n", "-c", "1", "-W", str(math.ceil(timeout))]
    if interface is not None:
        command.extend(["-I", interface])
    command.extend(["--", address])
    result = subprocess.run(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=math.ceil(timeout) + 1,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise RuntimeError(result.stderr.strip() or f"ping terminou com código {result.returncode}")


def probe_tcp(address: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((address, port), timeout):
            return True
    except TimeoutError:
        return False
    except OSError as error:
        if error.errno in {errno.ECONNREFUSED, errno.ECONNRESET, errno.EHOSTUNREACH, errno.ENETUNREACH}:
            return False
        raise
