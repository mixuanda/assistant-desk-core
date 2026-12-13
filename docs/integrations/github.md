# GitHub App

Use a dedicated GitHub App installation with access to one selected test repository. ADC signs a short-lived app JWT, verifies the repository installation and obtains repository-scoped installation tokens. There is no branch-write, merge or shell capability in this adapter.

## Configure

1. In GitHub account or organization settings, create a GitHub App. Choose the narrowest installation audience. Keep the webhook inactive until you have the connection-specific callback. Create a high-entropy webhook secret.
2. Enable repository Metadata read. Add only the permissions required by the selected operations. Generate an app private key and store the PEM securely. Install the app on the selected repository and note its numeric installation ID and numeric app ID. These differ from the OAuth client ID.
3. In ADC select **Connections → New connection → GitHub App**. Set the boundary, repository as `owner/repository`, installation ID, app ID, complete PEM and webhook secret. Optionally set an exact test mention such as `@studio-helper`, expected bot login and a route agent. Choose matching operations.
4. Run **Test connection**. Confirm the repository and expected `app-slug[bot]` author. Installation tokens are requested on demand and are not stored as persistent ADC credentials.
5. Set the GitHub webhook URL to the ADC connection callback, content type JSON and the same secret. Subscribe only to needed Issues, Issue comments, Pull requests, Check runs or Workflow runs. Enable delivery. Test the signed ping and one authentic repository event.

| Operation | GitHub repository permission | Required input |
| --- | --- | --- |
| `repository.read` | Metadata read | None |
| `issue.read` | Issues read | `number` as a string |
| `pull.read` | Pull requests read | `number` as a string |
| `checks.list` | Checks read | `sha` |
| `runs.list` | Actions read | None |
| `issue.comment` | Issues write, subject to the target repository's comment permissions | `number` and `text` |

Inspect a test issue, PR and run URL. Attach their canonical evidence IDs or URLs to a task result. A newly created human issue comment matching the configured mention can be routed for review when automation is enabled. ADC deduplicates repeated signed bodies and retains the original delivery ID, object reference and head SHA when available. Other repository notifications remain available to inspect. A bot-authored comment is ignored to prevent feedback loops. Request one approved comment in a sandbox and check the independent bot login and original issue or PR number. ADC does not change branch protection or CI configuration.

Use **Verify reply** on a successful `issue.comment` with `issue.read` enabled. ADC obtains a fresh installation token for the single read, fetches the exact comment and compares the issue URL, bot and body. See [reply verification](../reply-verification.md). On a connection test ADC checks the complete requested permission set. For individual operations it requests only metadata and the operation's permissions.

A mention matches the configured name as a complete token. A suffix such as `-staging` cannot trigger a shorter name. A follow-up created comment can continue a successful checkpoint or external session only with the same connection, repository, issue object, number, numeric sender ID and agent. Prior comments lacking these identifiers start a separate conversation. Signed bot-generated workflow and check runs are informational. They cannot trigger automatic work.

If testing fails, verify GitHub clock skew, app key, selected installation, exact repository, organization approval and allowed permissions. If events fail, check the delivery signature, payload content type and path. For an ambiguous comment outcome, inspect the original thread before trying again. To revoke, stop webhook delivery, revoke locally, remove the app installation and retire private keys and signing secrets.

[GitHub App authentication](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app) · [Webhook validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
