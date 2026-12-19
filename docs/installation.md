# Installation

Use one control-plane process and a persistent local filesystem. SQLite needs working file locks. Keep the database on the control-plane host. Additional workers communicate over HTTP(S). See [platform evidence](compatibility.md) for the tested combinations.

## Docker Compose

Install Docker Engine with BuildKit and Docker Compose v2. Use a checkout or the unpacked source archive from the same revision as this guide. Run the commands from the directory containing `compose.yaml` and `pyproject.toml`.

```sh
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose exec adc adc doctor
docker compose exec adc cat /var/lib/adc/setup-code
```

Open [the local dashboard](http://127.0.0.1:8787). Use the setup code in a private terminal. A missing file after registration is expected. Verify `curl -fsS http://127.0.0.1:8787/healthz` and follow [first run](quick-start.md). Check `GET /readyz` for admission to service. It returns HTTP 503 when the installation is fenced, required background tasks stop, an active background operation fails until its next successful cycle, or the schema check fails. The container health check uses this endpoint. An unclaimed installation can be ready for setup. A healthy host alone does not verify connected providers.

The service runs as UID/GID 10001, with a read-only root filesystem, writable named volume at `/var/lib/adc` and temporary storage at `/tmp`. If you replace the named volume with a host directory, create it for that UID with mode 0700. Rootless Docker may map the UID. Use the engine's ownership mapping. Never loosen the directory to world access.

The build uses the locked Node and Python dependencies. On networks with an approved private TLS trust anchor, supply the combined CA file as a BuildKit secret for this build only.

```sh
docker build --secret id=proxy_ca,src=/path/to/combined-ca.pem -t assistant-desk-core:local .
docker compose up -d --no-build
```

The build stages read the secret from a temporary mount. Do not copy a private certificate, tunnel token, login state or ADC volume into the build context.

## Install a prebuilt wheel

Download the five assets from the [0.13.0 distribution directory](https://github.com/mixuanda/assistant-desk-core/tree/release-assets/0.13.0) into one new directory. Include the wheel, `runtime-0.13.0.txt`, `assistant-desk-core-0.13.0-source.zip`, the CycloneDX JSON inventory and `SHA256SUMS`. GitHub also generates source archives with different filenames and digests.

The wheel includes the dashboard. Use a dedicated Python 3.12 environment with [uv](https://docs.astral.sh/uv/getting-started/installation/). Node and Docker are optional. Verify the checksum manifest through a trusted channel. Run the commands from the download directory and stop if verification fails.

```sh
sha256sum -c SHA256SUMS
umask 077
export ADC_HOME="$HOME/.local/share/adc"
mkdir -p "$HOME/.local/share"
uv venv --python 3.12 "$HOME/.local/share/adc-venv"
export PATH="$HOME/.local/share/adc-venv/bin:$PATH"
uv pip sync --require-hashes --python "$HOME/.local/share/adc-venv/bin/python" runtime-0.13.0.txt
uv pip install --python "$HOME/.local/share/adc-venv/bin/python" --no-index --no-deps ./assistant_desk_core-0.13.0-py3-none-any.whl
uv pip check --python "$HOME/.local/share/adc-venv/bin/python"
adc doctor
adc serve
```

Use an unused environment directory. In another terminal read `$HOME/.local/share/adc/setup-code` and follow [first run](quick-start.md). Check `GET /readyz` for admission to service. It returns HTTP 503 when the installation is fenced, required background tasks stop, an active background operation fails until its next successful cycle, or the schema check fails. The container health check uses this endpoint. An unclaimed installation can be ready for setup. A healthy host alone does not verify connected providers. The wheel contains ADC, migrations, dashboard assets and license notices. The hashed runtime file installs the reviewed dependencies before the local wheel. Use the source instructions below to rebuild the dashboard.

The wheel also installs `adc-gemini`. [Gemini Team](gemini.md) uses its own service account, OAuth state and HTTPS hostname. The main service starts without a Gemini connection.

## Native Linux

Install Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 24 with npm. Use a dedicated unprivileged account.

```sh
umask 077
export ADC_HOME="$HOME/.local/share/adc"
uv sync --locked
npm --prefix dashboard ci --ignore-scripts
npm --prefix dashboard run build
uv run adc doctor
uv run adc serve
```

In a separate terminal using the same account, read `$HOME/.local/share/adc/setup-code`. The server defaults to `127.0.0.1:8787`. The static bundle lives in `adc/static`. Rebuild after changing the UI. A worker-only host can skip Node and the dashboard build. To package a complete wheel, build the dashboard first, then run `uv build --wheel` and install the wheel on a host with compatible Python and dependencies.

For a headless setup, run `uv run adc init --project Studio` before the first login, then use [configuration](configuration.md). The password prompt is private. The persistent directory stays outside the checkout.

## VPS, Oracle Cloud and Google Cloud

1. Provision a Linux host with local persistent storage and an unprivileged service user. Apply OS updates, time synchronization and disk encryption. Reserve a separate off-host backup destination.
2. Keep the ADC port on loopback. Use an authenticated SSH forward for the initial setup if necessary. Run `ssh -N -L 8787:127.0.0.1:8787 operator@your-host` on the administrator machine. Open the loopback URL, initialize the instance and close the forward after setup.
3. Choose a [network layout](networking.md). Keep SSH forwarding for private access or configure a trusted HTTPS domain. Set `ADC_ORIGIN=https://desk.example.org` in the service environment or Compose `.env`. Recreate the service. Preserve the original Host header. An example [Caddyfile](../deploy/Caddyfile) forwards to loopback. Use the optional [Cloudflare guide](cloudflare.md) for an outbound tunnel.
4. With a public reverse proxy, restrict network ingress to the proxy's TLS ports and your existing management controls. With a tunnel, no additional inbound ADC port is needed. In OCI, apply the same policy to the VCN security list or NSG. In GCP, verify VPC firewall rules, instance service account and egress. No cloud API key is needed by ADC.
5. Verify `https://desk.example.org/healthz` through your access policy, then sign in again. Check **Settings**, worker heartbeats, and new provider callback URLs. Re-register all callback URLs when changing origins.
6. For remote nodes install just the Python package, provision a private work directory and follow [worker pairing](workers.md). Do not distribute the control-plane key, database, browser cookies, or delegated account tokens to nodes.

A [systemd unit](../deploy/adc.service) is included for a native deployment at `/opt/adc`. Build the application there first. Create system user `adc` and a root-owned environment file `/etc/adc/adc.env` with mode 0600. Set `ADC_ORIGIN` and any allowed callback hosts. Install the unit in `/etc/systemd/system`, run `systemctl daemon-reload`, then `systemctl enable --now adc`. Verify `systemctl status adc` and the health endpoint. The unit provisions `/var/lib/adc` with mode 0700. Stop it with `systemctl disable --now adc` before changing the active data directory.

## Remove or roll back

Stop the service, remove only routes and service credentials created for this installation, and revoke provider authorizations. Keep the key and [snapshot](backup.md) until the retention window ends. `docker compose down` preserves state by default. Do not add the volume-removal flag to a production command.
