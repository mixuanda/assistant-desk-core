"""Listen once for a new probe through MCP. Acknowledge only with --ack-probe."""

import argparse
import asyncio
import json
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from adc.config import valid_origin
from adc.workers.node import access_headers


async def listen(acknowledge):
    key = Path(os.environ["ADC_TOKEN_FILE"])
    if key.stat().st_mode & 0o077:
        raise SystemExit("Use a private token file (0600)")
    headers = {**access_headers(), "Authorization": "Bearer " + key.read_text().strip()}
    url = valid_origin(os.environ.get("ADC_MCP_ORIGIN") or os.environ["ADC_ORIGIN"]) + "/mcp"
    changes = asyncio.Event()
    uri = "adc://inbox/pending"

    async def on_message(message):
        item = getattr(message, "root", None)
        if (
            getattr(item, "method", None) == "notifications/resources/updated"
            and str(item.params.uri) == uri
        ):
            changes.set()

    async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(15, read=60)) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(*streams[:2], message_handler=on_message) as session:
                info = await session.initialize()
                if not info.capabilities.resources or not info.capabilities.resources.subscribe:
                    raise ValueError("The client needs live HTTP resources and an inbox grant.")

                async def call(name, **params):
                    result = await session.call_tool(name, params)
                    if result.isError:
                        raise ValueError("MCP tool failed. Check identity and grants.")
                    return json.loads(result.content[0].text)

                actor = await call("whoami")
                if (actor["id"], actor["project_id"]) != (
                    os.environ["ADC_AGENT"],
                    os.environ["ADC_PROJECT"],
                ):
                    raise ValueError("The credential belongs to a different identity or project.")
                target = next(
                    r.uri for r in (await session.list_resources()).resources if str(r.uri) == uri
                )
                await session.subscribe_resource(target)
                try:
                    # Skip all historical events, including probes that were left unacknowledged.
                    after = 0
                    while page := await call("list_inbox", after=after, pending=True, limit=100):
                        after = page[-1]["seq"]
                    print("Listening. Send an inbox probe to this agent within 90 seconds.", flush=True)
                    async with asyncio.timeout(90):
                        while True:
                            await changes.wait()
                            changes.clear()
                            while page := await call("list_inbox", after=after, pending=True, limit=100):
                                for event in page:
                                    after = event["seq"]
                                    if event["type"] == "connection.probe":
                                        print("Received probe", event["id"])
                                        if acknowledge:
                                            receipt = await call("ack_event", event_id=event["id"])
                                            print("Acknowledged", receipt["received"])
                                        return
                finally:
                    await session.unsubscribe_resource(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ack-probe", action="store_true", help="Confirm the first new probe only")
    try:
        asyncio.run(listen(parser.parse_args().ack_probe))
    except Exception as exc:
        raise SystemExit(
            f"Probe check failed ({type(exc).__name__}). Check origin, expected agent, grant and stream policy."
        ) from None
