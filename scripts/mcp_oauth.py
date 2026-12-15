"""Exercise the MCP SDK's OAuth client against a disposable ADC only.

No browser, vendor login or external redirect is used. The test intercepts each
return URL after ADC's private consent step and validates issuer and state.
"""

from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata
from smoke import check

HOSTED = "https://mcp.example.org"
CALLBACKS = {
    "chatgpt": "https://chatgpt.com/connector_platform_oauth_redirect",
    "cowork": "https://claude.ai/api/mcp/auth_callback",
}


class LocalOrigin(httpx.AsyncHTTPTransport):
    """Model a proxy preserving Host. Only open sockets to the local test process."""

    def __init__(self, port):
        super().__init__(trust_env=False)
        self.port = port

    async def handle_async_request(self, request):
        check(str(request.url).startswith(HOSTED + "/"), "Unexpected external destination")
        local = httpx.Request(
            request.method,
            request.url.copy_with(scheme="http", host="127.0.0.1", port=self.port),
            headers=request.headers,
            stream=request.stream,
            extensions=request.extensions,
        )
        return await super().handle_async_request(local)


class Memory:
    tokens = client = reply = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client

    async def callback(self):
        return self.reply


@asynccontextmanager
async def hosted(owner, pid, agents, provider, origin, transport, *, choose=None, share=None):
    memory = Memory()
    private = str(owner.base_url).rstrip("/")
    callback = CALLBACKS[provider]
    endpoint = origin + "/mcp"
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=15) as server:

        async def authorize(url):
            check(url.startswith(origin + "/oauth/authorize?"), "Unexpected authorization origin")
            result = await server.get(url)
            location = result.headers.get("location", "")
            check(
                result.status_code == 303 and location.startswith(private + "/?consent="),
                "Expected a private dashboard consent prompt",
            )
            pending = parse_qs(urlsplit(location).query)["consent"][0]
            path = "/api/v1/consent/" + pending
            info = owner.get(path).raise_for_status().json()
            check(
                info["provider"] == provider
                and info["redirect_uri"] == callback
                and info["resource"] == endpoint
                and info["scopes"] == ["dispatch", "inbox", "read"],
                "Unexpected client, callback, resource or scope",
            )
            decision = {"project_id": pid, "allow": True}
            expected = (provider, {"chatgpt": "dot", "cowork": "duet"}[provider])
            check(info["providers"] == list(expected), "Unexpected identity choices")
            for peer, ident in agents.items():
                if peer not in expected:
                    wrong = owner.post(path, json={**decision, "agent_id": ident})
                    check(wrong.status_code == 403, "Consent crossed vendors")
            if share:
                decision["alternate_agent_id"] = agents[share]
            response = owner.post(
                path, json={**decision, "agent_id": agents[choose or provider]}
            ).raise_for_status()
            redirect = response.json()["redirect"]
            check(redirect.partition("?")[0] == callback, "Unexpected return URL")
            fields = parse_qs(urlsplit(redirect).query)
            check(
                fields["iss"] == [origin] and len(fields["code"]) == len(fields["state"]) == 1,
                "Incorrect issuer",
            )
            memory.reply = (fields["code"][0], fields["state"][0])

        auth = OAuthClientProvider(
            server_url=endpoint,
            client_metadata=OAuthClientMetadata(
                client_name="ADC disposable SDK client",
                redirect_uris=[callback],
                token_endpoint_auth_method="none",
            ),
            storage=memory,
            redirect_handler=authorize,
            callback_handler=memory.callback,
            timeout=30,
        )
        async with httpx.AsyncClient(
            transport=transport, auth=auth, timeout=30, follow_redirects=False
        ) as client:
            async with streamable_http_client(endpoint, http_client=client) as streams:
                async with ClientSession(*streams[:2]) as session:
                    info = await session.initialize()
                    check(info.serverInfo.name == "assistant-desk-core", "Unexpected MCP server")
                    yield session
            check(memory.tokens and memory.tokens.refresh_token, "No OAuth refresh grant")
            form = {
                "client_id": memory.client.client_id,
                "grant_type": "refresh_token",
                "refresh_token": memory.tokens.refresh_token,
                "resource": endpoint,
            }
            response = await server.post(origin + "/oauth/token", data=form)
            check(response.status_code == 200, "Refresh failed")
            replacement = response.json()
            check(replacement["refresh_token"] != form["refresh_token"], "Refresh grant did not rotate")

            async def probe(token):
                response = await server.post(
                    endpoint,
                    headers={"Authorization": "Bearer " + token},
                    json={"id": 1, "jsonrpc": "2.0", "method": "tools/list"},
                )
                return response.status_code

            check(await probe(memory.tokens.access_token) == 401, "Old access credential still usable")
            check(await probe(replacement["access_token"]) == 200, "New access credential failed")
            replay = await server.post(origin + "/oauth/token", data=form)
            check(
                replay.status_code == 400 and await probe(replacement["access_token"]) == 401,
                "Refresh reuse did not close the test grant",
            )
