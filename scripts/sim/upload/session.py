"""Private control and evidence channels for the persistent ARM64 test process."""

from array import array
from contextlib import contextmanager
from http.client import HTTPResponse
import json
import socket
import subprocess


def accepted():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        client = socket.create_connection(listener.getsockname(), timeout=8)
        server, _ = listener.accept()
    return client, server


class Exchange:
    def __init__(self, client, side):
        self.client = client
        self.side = side

    def resume(self):
        self.side.sendall(b"+")

    def finish(self):
        # The worker closes the evidence socket only after releasing its files.
        with self.side.makefile("rb") as stream:
            evidence = stream.read(4 * 1024 * 1024 + 6)
        if self.client.fileno() < 0:
            return None, {}, evidence
        with HTTPResponse(self.client) as response:
            response.begin()
            return response.status, json.loads(response.read()), evidence


class Session:
    def __init__(self, command):
        self.control, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        self.control.settimeout(8)
        with child:
            fd = child.fileno()
            self.process = subprocess.Popen([*command, str(fd), "--session"], pass_fds=(fd,))

    def close(self):
        self.control.close()
        try:
            if self.process.wait(timeout=10):
                raise RuntimeError("Persistent ARM64 session failed")
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()

    def control_op(self, op="snapshot"):
        self.control.sendall(op.encode())
        result = json.loads(self.control.recv(65536))
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    @contextmanager
    def start(self, wire, pause=None):
        client, server = accepted()
        side, writer = socket.socketpair()
        side.settimeout(8)
        with client, side:
            with server, writer:
                fds = array("i", [server.fileno(), writer.fileno()])
                self.control.sendmsg([(pause or "run").encode()],
                                     [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds)])
            client.sendall(wire)
            if pause and side.recv(1) != b"!":
                raise RuntimeError(f"Worker did not reach {pause} barrier")
            yield Exchange(client, side)

    def exchange(self, wire):
        with self.start(wire) as action:
            return action.finish()
