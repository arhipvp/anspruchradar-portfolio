"""Disposable QA only: forward SMTP to Mailpit and optionally lose DATA replies.

No SMTP content, recipient, token, or raw exception is logged.
"""

import asyncio
import json
import os

remaining = 0


async def control(reader, writer):
    global remaining
    try:
        line = await reader.readline()
        while await reader.readline() not in {b"\r\n", b""}:
            pass
        if line.startswith(b"POST /drop/"):
            count = int(line.split()[1].split(b"/")[-1])
            if not 0 <= count <= 2:
                raise ValueError
            remaining = count
        body = json.dumps({"remaining": remaining}).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\nConnection: close\r\n\r\n"
            + body
        )
        await writer.drain()
    except (OSError, ValueError):
        pass
    finally:
        writer.close()


async def smtp(reader, writer):
    global remaining
    upstream = None
    try:
        remote, upstream = await asyncio.open_connection("mailpit", 1025)
        state = {"data": False, "end": False}

        async def outgoing():
            while line := await reader.readline():
                if state["data"] and line == b".\r\n":
                    state["end"] = True
                upstream.write(line)
                await upstream.drain()

        async def incoming():
            global remaining
            while line := await remote.readline():
                if line.startswith(b"354 "):
                    state["data"] = True
                if state["end"] and line.startswith(b"250 "):
                    state.update(data=False, end=False)
                    if remaining:
                        remaining -= 1
                        return  # Mailpit accepted it; the sender never gets the reply.
                writer.write(line)
                await writer.drain()

        tasks = [asyncio.create_task(outgoing()), asyncio.create_task(incoming())]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    except OSError:
        pass
    finally:
        if upstream:
            upstream.close()
        writer.close()


async def main():
    if os.environ.get("NOTIFICATION_QA") != "isolated-synthetic-only":
        raise SystemExit("Only disposable notification QA may start the SMTP fault proxy")
    smtp_server = await asyncio.start_server(smtp, "0.0.0.0", 1025)
    control_server = await asyncio.start_server(control, "0.0.0.0", 8026)
    async with smtp_server, control_server:
        await asyncio.gather(smtp_server.serve_forever(), control_server.serve_forever())


if __name__ == "__main__":
    asyncio.run(main())
