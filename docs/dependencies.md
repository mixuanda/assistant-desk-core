# Dependencies and distribution

The application uses [uv.lock](../uv.lock) and [package-lock.json](../dashboard/package-lock.json). Inspect these files for the exact versions, sources and hashes. Build from reviewed lockfiles. This inventory records upstream metadata for this distribution. Check the actual package files and bundled notices when redistributing.

## Python runtime

| License in upstream package metadata | Packages |
| --- | --- |
| MIT | annotated-doc, annotated-types, anyio, FastAPI, Pydantic, pydantic-core, PyJWT, typing-inspection |
| BSD-3-Clause | Click, h11, httpcore, HTTPX, idna, pycparser, Starlette, Uvicorn |
| MIT-0 | cffi |
| Apache-2.0 OR BSD-3-Clause | cryptography |
| Apache-2.0 | opentelemetry-api |
| MPL-2.0 | certifi |
| PSF-2.0 | typing-extensions |

Python dependencies are installed separately. Preserve their distribution notices and any bundled native library terms in deployed images. Keep the upstream certificate store unmodified. If redistributing MPL-covered files, retain their notices and make the corresponding source available under the applicable terms. Review the exact upstream release for each target architecture.

## Dashboard runtime

| Package | License | Distribution detail |
| --- | --- | --- |
| React, React DOM, scheduler | MIT | Compiled into the browser bundle |
| lucide-react | ISC, with the included Feather MIT terms | Selected icons compiled into the UI |
| Inter variable font via Fontsource | SIL OFL 1.1 | Self-hosted font assets |

The [build](../dashboard/vite.config.ts) reads the license files of the bundled packages and includes `/assets/third-party-licenses.txt` with the dashboard. Check this file inside each wheel and image. Keep font attribution and reserved-name restrictions intact. Update the list when adding a runtime dependency.

## Runtime inventory

The [release builder](../scripts/release.py) exports a CycloneDX 1.5 JSON inventory for the locked Python runtime and the dependencies distributed in the browser. npm hashes refer to the original registry tarballs. The checksum manifest covers the wheel, including the compiled assets. The inventory excludes development tools, image layers, the interpreter, optional provider clients and native libraries bundled inside upstream binaries. Review their notices separately.

## Build and release tools

The Python installer, wheel builder, development tools, npm packages used during compilation and base operating system images have their own licenses. The lockfiles include platform-specific and development packages that do not execute in the final browser bundle. Preserve notices for anything redistributed. Review new lockfile entries and inspect build results before release. Docker uses separate Node and Python build stages and only copies the production Python environment into the final Python image. No vendor CLI, proprietary login profile, model weights or tunnel software is embedded.

See the [release review](../CONTRIBUTING.md) and [security guide](../SECURITY.md). A dependency audit cannot certify the application, the operating system image or upstream account permissions.
