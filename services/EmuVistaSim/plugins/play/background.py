"""Run a Play launcher in its own session and wait until its HTTP server is ready."""

import os
import signal
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryFile

READY_FD = "EMUVISTA_PLAY_READY_FD"


def announce_ready(message):
    # Only the managed child has this pipe. Close it before accepting requests.
    fd = os.environ.pop(READY_FD, None)
    if fd is None:
        print(message, flush=True)
        return
    # Release the terminal or temporary file before serving browser requests.
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with os.fdopen(int(fd), "w") as pipe:
        print(message, file=pipe)


def manage(runtime: Path, key: str, *, stop: bool, show_startup: bool = False, after_stop=None):
    """Keep one background process per deployment or manual Play port on Linux/WSL."""
    import fcntl

    runtime.mkdir(parents=True, exist_ok=True)
    pid_file = runtime / f"{key}.pid"
    # The child inherits the lock. A stale PID after a crash cannot own this lock.
    with pid_file.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not stop:
                raise RuntimeError("服务已在运行。修改启动参数前请先用 --stop 停止。") from None
            lock.seek(0)
            pid = int(lock.read())
            try:
                if not any(fd.resolve() == pid_file for fd in Path(f"/proc/{pid}/fd").iterdir()):
                    raise RuntimeError("无法确认 Play 进程归属，未发送停止信号。")
                os.kill(pid, signal.SIGTERM)
            except (FileNotFoundError, ProcessLookupError):
                pass
            deadline = time.monotonic() + 60
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待服务停止超时。") from None
                    time.sleep(0.1)
            print("后台服务已停止。")
        else:
            if stop:
                print("后台服务未运行。")
        if stop:
            # Keep the deployment lock until cleanup finishes, even on a later retry.
            if after_stop:
                after_stop()
            return

        read_fd, write_fd = os.pipe()
        # Inherit both terminal descriptors so Compose can render native progress.
        with os.fdopen(read_fd) as ready, (nullcontext() if show_startup else TemporaryFile()) as stream:
            with os.fdopen(write_fd, "w"):
                child = subprocess.Popen(
                    [sys.executable, "-u", "-B", *sys.argv, "--foreground"],
                    stdin=subprocess.DEVNULL, stdout=stream, stderr=None if show_startup else subprocess.STDOUT,
                    start_new_session=True, pass_fds=(lock.fileno(), write_fd),
                    env={**os.environ, READY_FD: str(write_fd)},
                )
            lock.truncate(0)
            lock.write(str(child.pid))
            lock.flush()
            try:
                message = ready.readline()
            except KeyboardInterrupt:
                os.killpg(child.pid, signal.SIGINT)
                child.wait()
                raise
            if not message:
                child.wait()
                if show_startup:
                    raise RuntimeError(f"后台服务启动失败（退出码 {child.returncode}）。")
                stream.seek(0)
                detail = stream.read().decode(errors="replace").strip().splitlines()
                raise RuntimeError(detail[-1] if detail else "服务启动失败，可加 --foreground 查看详情。")
            print(message.strip())
