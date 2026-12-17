"""Each client has an independent role, capability declaration and acceptance record."""


def entry(
    title,
    adapter="external",
    status="unverified",
    note="Confirm MCP and event rights on this client.",
    *,
    suggested_role="executor",
):
    return {
        "name": title,
        "adapter": adapter,
        "status": status,
        "note": note,
        "external_client": adapter in {"external", "codex", "claude-code", "gemini-cli", "agy"},
        "suggested_role": suggested_role,
    }


AGENTS = {
    "text": entry(
        "Local text analyst",
        "text",
        "bundled",
        "Offline word analysis with resumable context. No AI account.",
    ),
    "local-model": entry(
        "Local model server",
        "local-model",
        "experimental",
        "Text-only Chat Completions on a paired worker. Choose its pinned model ID.",
    ),
    "chatgpt": entry("ChatGPT chat", suggested_role="coordinator"),
    "dot": entry("Dot", suggested_role="coordinator"),
    "work": entry("Work", suggested_role="coordinator"),
    "codex": entry(
        "Codex CLI", "codex", "experimental", "Needs a separately signed-in, isolated CLI node."
    ),
    "codex-cloud": entry("Codex Cloud"),
    "business": entry("Business Workspace Agent"),
    "claude": entry("Claude"),
    "duet": entry("Duet", suggested_role="coordinator"),
    "claude-code": entry(
        "Claude Code", "claude-code", "experimental", "Use an isolated Claude Code node."
    ),
    "cowork": entry("Claude Cowork", suggested_role="coordinator"),
    "gemini": entry("Gemini", suggested_role="coordinator"),
    "agy": entry(
        "Antigravity CLI",
        "agy",
        "experimental",
        "Use agy on a dedicated node for eligible Google AI accounts. Separate from Gemini CLI and Workspace.",
    ),
    "gemini-agent": entry(
        "Gemini Agent",
        note="For the Gemini Team gateway, register an organization coordinator with read, dispatch and inbox. Bind one managed organization text executor on the host.",
        suggested_role="coordinator",
    ),
    "minis": entry("Minis"),
    "workspace-agent": entry("Workspace Agent"),
    "gemini-cli": entry(
        "Gemini CLI",
        "gemini-cli",
        "experimental",
        "For eligible Code Assist organizations. For personal Google AI plans, choose Antigravity CLI.",
    ),
    "openai": entry(
        "OpenAI API", "model-api", "experimental", "Billed API. Requires a separate API key."
    ),
    "anthropic": entry(
        "Anthropic API", "model-api", "experimental", "Billed API. Requires a separate API key."
    ),
    "google-ai": entry(
        "Gemini API", "model-api", "experimental", "Billed API. Requires a separate API key."
    ),
    "custom": entry(
        "Custom agent",
        "external",
        "extensible",
        "Use a scoped REST or MCP credential, or a custom worker.",
    ),
}

MANAGED = ["text", "model-api"]
