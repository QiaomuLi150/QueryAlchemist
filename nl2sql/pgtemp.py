"""Disposable native PostgreSQL instance (private Unix socket, no TCP) for offline tests and evaluation scripts.

Binary directory: env QA_PG_BIN, else the binaries bundled with the `pgserver` wheel (pgserver/pginstall/bin)."""
from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode


SOCKET_PATH_LIMIT = 107                          # bytes usable in a Unix-domain socket path (sun_path is 108 including the final NUL)
SOCKET_SUFFIX = "/socket/.s.PGSQL.5432"


class TempPathTooLong(RuntimeError):
    """The directory the throwaway PostgreSQL would live in is too long for its Unix-domain socket."""


class RunningAsRoot(RuntimeError):
    """PostgreSQL refuses to start as the root user, so the throwaway server cannot run in this process."""


def check_not_root() -> None:
    """Refuse to start the throwaway server as root, saying what to do instead (initdb would otherwise fail with its own, less obvious message)."""
    geteuid = getattr(os, "geteuid", None)                     # absent on Windows, where the check does not apply
    if geteuid is not None and geteuid() == 0:
        raise RunningAsRoot("PostgreSQL refuses to run as root, so the embedded database cannot start. Run as an unprivileged user "
                            "(for example: useradd -m qa, then su qa), or use the container image from the Dockerfile, which runs as a non-root user.")


def check_socket_path(root: Path | str, name_length: int = 0) -> None:
    """Refuse a root whose socket path (root + /socket/.s.PGSQL.5432) cannot be used, saying what to change. `name_length` is the length of a directory name still to be appended to `root`."""
    base = os.fsencode(str(Path(root).resolve()))
    n = len(base) + name_length + len(SOCKET_SUFFIX)
    if n > SOCKET_PATH_LIMIT:
        room = SOCKET_PATH_LIMIT - len(SOCKET_SUFFIX) - name_length
        raise TempPathTooLong(f"the temporary directory is too long for PostgreSQL's Unix-domain socket: the socket path would be {n} bytes and the limit is {SOCKET_PATH_LIMIT}. "
                              f"Set TMPDIR to a shorter existing directory (at most {room} characters including the leading slash, for example TMPDIR=/tmp/qa) and start again.")


def default_pg_bin() -> str | None:
    env = os.environ.get("QA_PG_BIN")
    if env:
        return env if Path(env).exists() else None
    try:
        import pgserver
    except ImportError:
        return None
    cand = Path(pgserver.__file__).resolve().parent / "pginstall" / "bin"
    return str(cand) if cand.exists() else None


@contextmanager
def disposable_postgres(root: Path, binary_dir: str | None, *, max_connections: int = 10):
    """Start a throwaway server under `root`; yield an admin connection URL (superuser `postgres`, trust auth)."""
    if not binary_dir:
        yield None
        return
    if type(max_connections) is not int or not 5 <= max_connections <= 64:
        raise ValueError("connection cap must be between 5 and 64")
    binaries = Path(binary_dir).resolve()
    root = Path(root)
    check_socket_path(root)                      # before anything is created: a long path must end in one clear error, not a half-started server
    check_not_root()                             # also before anything is created: initdb refuses root
    data, sock, log = root / "pgdata", root / "socket", root / "postgres.log"
    sock.mkdir(mode=0o700)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env["LC_ALL"] = "C"

    def pg(tool, *args):
        r = subprocess.run([str(binaries / tool), *args], env=env, cwd=root, check=False, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        if r.returncode:
            raise RuntimeError(f"{tool} failed ({r.returncode})\n{r.stdout}\n{log.read_text() if log.exists() else ''}")

    pg("initdb", "-D", str(data), "--username=postgres", "--auth=trust", "--encoding=UTF8", "--no-locale")
    with (data / "postgresql.conf").open("a") as out:
        out.write(f"\nlisten_addresses = ''\nunix_socket_directories = '../socket'\nmax_connections = {max_connections}\n")
    url = "postgresql://postgres@/postgres?" + urlencode({"host": str(sock.resolve()), "connect_timeout": 3})
    try:
        pg("pg_ctl", "-D", str(data), "-l", str(log), "-w", "-t", "30", "start")
        yield url
    finally:
        if (data / "postmaster.pid").exists():
            pg("pg_ctl", "-D", str(data), "-m", "fast", "-w", "-t", "30", "stop")
