#!/usr/bin/env python3
"""Preview H98 or E98 in a host browser through the demo workstations."""

import argparse
import asyncio
from functools import partial
import subprocess


WORKSTATIONS = {
    10898: 'as164h-office_employee-10.164.50.10',
    10899: 'as163h-visitor-10.163.0.30',
    10900: 'as163h-remote_employee-10.163.0.31',
    10902: 'as164h-branch_employee-10.164.51.10',
    10901: 'as164h-admin-10.164.40.10',
}
WEB_PORTS = {name + '.alipay.com': (80,) for name in (
    'www', 'wallet',
    'portal', 'ops', 'sso', 'erp', 'cloud', 'projects', 'helpdesk', 'wiki',
)}
WEB_PORTS.update({'chat.alipay.com': (443,), 'developers.alipay.com': (9443, 8243),
                  'audit.alipay.com': (3000,)})


async def destination(reader, writer):
    # SOCKS5 CONNECT with remote DNS only. Reject external domains and raw IPs.
    version, count = await reader.readexactly(2)
    if version != 5 or 0 not in await reader.readexactly(count):
        writer.write(b'\x05\xff')
        return
    writer.write(b'\x05\x00')
    if await reader.readexactly(4) == b'\x05\x01\x00\x03':
        length = (await reader.readexactly(1))[0]
        host = (await reader.readexactly(length)).decode('ascii').lower()
        port = int.from_bytes(await reader.readexactly(2), 'big')
        if port in WEB_PORTS.get(host, ()):
            return host, str(port)
    writer.write(b'\x05\x02\x00\x01' + bytes(6))


async def transfer(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def preview(reader, writer, *, node):
    process = None
    tasks = []
    try:
        target = await asyncio.wait_for(destination(reader, writer), 10)
        if not target:
            return
        # Resolve and connect inside the workstation, preserving its firewall and VPN path.
        process = await asyncio.create_subprocess_exec(
            'docker', 'exec', '-i', node, 'nc', '-N', '-v', '-w', '90', *target,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            status = await asyncio.wait_for(process.stderr.readline(), 6)
        except asyncio.TimeoutError:
            status = b''
        if b'succeeded!' not in status:
            writer.write(b'\x05\x04\x00\x01' + bytes(6))
            return
        writer.write(b'\x05\x00\x00\x01' + bytes(6))
        tasks = [asyncio.create_task(transfer(reader, process.stdin)),
                 asyncio.create_task(transfer(process.stdout, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError, UnicodeError):
        pass
    finally:
        writer.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if process:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 1)
            except asyncio.TimeoutError:
                process.terminate()
                await process.wait()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    running = subprocess.check_output(['docker', 'ps', '--format', '{{.Names}}'], text=True)
    missing = set(WORKSTATIONS.values()).difference(running.splitlines())
    if missing:
        parser.error('Start H98 or E98 first. Missing: ' + ', '.join(sorted(missing)))
    servers = [await asyncio.start_server(partial(preview, node=node), '127.0.0.1', port)
               for port, node in WORKSTATIONS.items()]
    for port, node in WORKSTATIONS.items():
        print(f'socks5://127.0.0.1:{port}  {node}')
    print('Public gateway: Website TCP 8094, Wallet TCP 8095, VPN UDP 1194. '
          'Local map: http://127.0.0.1:8080/', flush=True)
    await asyncio.gather(*(server.serve_forever() for server in servers))


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
