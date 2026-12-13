# Run a local text model without a vendor login

A paired worker can call a self-hosted model on its own loopback interface. The worker uses the Chat Completions wire format. ADC never downloads weights, starts a user-specified executable, chooses a server from a task prompt or forwards an ADC credential to the model. Choose and license your model separately. See [compatibility](compatibility.md) for the exact evidence boundary.

## Requirements

- A paired [worker](workers.md) under a dedicated account. A separate local process on the control-plane host is sufficient. Use the same network namespace for the worker and its model server.
- A trusted text-only inference service that listens on `127.0.0.1`. It must support `GET /v1/models` and non-streaming `POST /v1/chat/completions` on one port. Use a private, isolated machine or container network namespace. Do not publish this port or connect it to a public proxy.
- One exact model ID, available memory, a context window suitable for your input, and authorization to process the project’s data. Review server logging, model behavior, downloads, plugins, network egress and any upstream relay. A loopback address alone cannot guarantee local processing.
- The node can send a server-specific bearer credential from an optional mode 0600 file. The control plane does not need this key. Keep model keys separate from pairing credentials.

## 1. Prepare the model service

Use an existing local server or one of these examples. Check flags and model terms for your own version. These are configuration recipes. Actual server versions and models require individual verification.

### Ollama

1. Use the [official installer](https://ollama.com/download) for the selected host. Start the local service if it is not already running. For a dedicated foreground service run `OLLAMA_HOST=127.0.0.1:11434 ollama serve`.
2. In a second terminal run `ollama list`. If you need a new model, choose a permitted model and approve the download and disk usage before running `ollama pull MODEL_NAME`. Avoid cloud-backed models for an offline deployment.
3. Confirm the [OpenAI-compatible API](https://docs.ollama.com/api/openai-compatibility). Use the full ID including its tag as returned in the model list. A short alias may produce a different ID in the response.

### llama.cpp

1. Install a compatible [llama-server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) and obtain a reviewed local GGUF model with a supported chat template.
2. Start it under a dedicated account. For example, run `llama-server --host 127.0.0.1 --port 8080 --model /models/approved.gguf --alias studio-local`.
3. Confirm that `/v1/models` lists `studio-local` and that chat responses use this same ID. Use `--local-port 8080` in the worker command below.

For a server without authentication, check the model list from the worker’s own network namespace. Replace the example port when necessary.

```sh
curl --noproxy '*' -fsS http://127.0.0.1:11434/v1/models
```

For a protected server, use its private administration tools or let the ADC node check the list. Do not place a token in command arguments. The adapter does not follow redirects or use environment proxies for the loopback requests.

## 2. Start the paired worker

Follow [worker enrollment](workers.md) first. Stop any previous worker process using that credential after draining active leases. On the node, replace `MODEL_ID` with the exact ID from the previous step.

```sh
adc worker --file "$HOME/.config/adc/node.json" \
  --directory "$HOME/adc-work" \
  --adapters local-model --local-model MODEL_ID --local-port 11434
```

From a checkout use `uv run --locked adc worker` with the same flags. For a protected endpoint add `--local-key-file /run/secrets/model.key`. The file contains only the model-server token. Use a dedicated, short-lived key. A worker can also advertise offline text analysis with `--adapters local-model text`.

The worker reports its selected model to **Workers & sessions** and advertises the adapter only after a successful model-list check. This is a reachability and configuration check. It does not certify generated output.

## 3. Register and verify

1. Open **Agents → Register agent → Local model server**. Choose the paired worker and matching personal or organization boundary. Confirm the displayed model ID and give the agent its own name, local account label and capabilities. Use a new identity for a different model.
2. Assign a short, disposable text task. Keep the default model approval policy. Inspect the prompt and worker before approving in **Approvals**. No task can override the server URL, headers or model ID. The worker submits plain-text turns, never tools or arbitrary request options.
3. Confirm actual acceptance and start, a successful text result, matching model and worker, result digest and any provider-reported token counts. ADC rejects mismatched model IDs, unfinished generations, tool calls and empty text. A server that omits usage leaves usage unknown.
4. Choose **Continue** and refer to the first turn. Confirm the same ADC session and the prior turn in the bounded conversation checkpoint. This adapter carries context through a local transcript. It does not depend on a provider session. Older whole turns are dropped when necessary, and an oversized final pair may be shortened. Avoid supplying credentials or sensitive source material.
5. If using an AI assistant for installation, give it the allowed endpoint port, model ID, worker and private file references. Have it verify only the approved model and a synthetic prompt. The owner should inspect the prompt and approve the pilot.

## Troubleshooting and revocation

- A healthy worker without `local-model` in the adapter list could not confirm the model. Inspect the port, API paths, exact ID, credentials and service availability. The worker checks again automatically. Offline or mismatched work remains queued.
- A failure after a successful listing can indicate an unsupported template, context limit, different model ID, server-side tool invocation or unexpected response structure. Check the server privately. The adapter does not store an upstream error body.
- On timeout or cancellation, inspect the model process before retrying. HTTP cancellation stops waiting locally. A model server may continue computing after a disconnect.
- Drain or cancel outstanding work, disable the agent and stop the worker. Start a replacement without `local-model` if other tasks remain. Revoke the node credential and model-server key as appropriate. Stop only the model service created for this installation. Apply the host’s retention policy to logs and the model cache.
