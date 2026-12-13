"""Docker ingress. Relay accepted TCP connections only to the private WebUI socket."""

import asyncio
import errno
import os
import socket
import sys

SOCKET = os.environ['LOCALAI_SOCKET']
PORT = int(os.getenv('PORT', '8080'))
BIND = os.getenv('HOST', '0.0.0.0')
LIMIT = 128
active = 0


def restrict_new_sockets():
    """After bind, the Linux relay needs accept() and Unix socket clients only.

    Bind libseccomp's public C ABI directly to avoid adding a package installer
    or an architecture-specific syscall table to the isolated relay image.
    """
    import ctypes as c

    class Arg(c.Structure):
        _fields_ = [('arg', c.c_uint), ('op', c.c_int), ('a', c.c_uint64), ('b', c.c_uint64)]

    allow, denied, not_equal = 0x7FFF0000, 0x00050000 | errno.EPERM, 1
    lib = c.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Arg)]
    lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(allow)
    if not ctx:
        raise RuntimeError('Could not initialize gateway isolation.')
    try:
        family = Arg(0, not_equal, socket.AF_UNIX, 0)
        for name in (b'socket', b'socketpair'):
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add_array(ctx, denied, nr, 1, c.byref(family)) != 0:
                raise RuntimeError('Could not restrict new gateway sockets.')
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError('Could not activate gateway isolation.')
    finally:
        lib.seccomp_release(ctx)
    # Fail closed without sending a packet or resolving a name.
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.socket(family, socket.SOCK_STREAM).close()
        except PermissionError:
            continue
        raise RuntimeError('Gateway socket isolation check failed.')


def restrict(event, args):
    if event == 'socket.connect' and args[1] != SOCKET:
        raise PermissionError('The local relay may only open the private WebUI socket.')


async def forward(reader, writer):
    while block := await reader.read(65536):
        writer.write(block)
        await writer.drain()


async def relay(client, downstream):
    global active
    if active >= LIMIT:
        downstream.close()
        return
    active += 1
    upstream = None
    tasks = []
    try:
        server, upstream = await asyncio.open_unix_connection(SOCKET)
        tasks = [asyncio.create_task(forward(client, upstream)), asyncio.create_task(forward(server, downstream))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except OSError:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if upstream:
            upstream.close()
        downstream.close()
        active -= 1


async def main():
    sys.addaudithook(restrict)
    # Bind synchronously on the event-loop thread. No worker threads exist
    # when the filter is installed. Start accepting after the self-test.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((BIND, PORT))
    if sys.platform == 'linux':
        restrict_new_sockets()
    server = await asyncio.start_server(relay, sock=listener, backlog=LIMIT)
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
