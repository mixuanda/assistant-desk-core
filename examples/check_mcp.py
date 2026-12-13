"""Read-only MCP discovery. Run with a scoped ADC_TOKEN_FILE in the environment."""

import json
import subprocess
import sys

process = subprocess.Popen(
    [sys.executable, "-m", "adc.cli", "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
)


def send(method, params, number=None):
    data = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        data["id"] = number
    process.stdin.write(json.dumps(data) + "\n")
    process.stdin.flush()
    if number is None:
        return None
    line = process.stdout.readline()
    if not line:
        raise SystemExit("Bridge closed. Check the executable and credential file.")
    response = json.loads(line)
    if "error" in response:
        raise SystemExit(response["error"]["message"])
    return response["result"]


try:
    hello = send(
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "adc-check", "version": "1"},
        },
        1,
    )
    print("Protocol", hello["protocolVersion"])
    send("notifications/initialized", {})
    identity = send("tools/call", {"name": "whoami", "arguments": {}}, 2)
    print(identity["content"][0]["text"])
    print("Tools", ", ".join(tool["name"] for tool in send("tools/list", {}, 3)["tools"]))
finally:
    process.stdin.close()
    process.wait(timeout=10)
