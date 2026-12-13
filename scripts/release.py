"""Build a checked ADC distribution from a Git tree in a fresh directory."""

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ("react", "react-dom", "scheduler", "lucide-react", "@fontsource-variable/inter")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def export_source(tree, target):
    raw = subprocess.check_output(["git", "archive", "--format=tar", tree], cwd=ROOT)
    files = []
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for entry in archive:
            path = Path(entry.name)
            require(
                not path.is_absolute() and ".." not in path.parts and (entry.isdir() or entry.isfile()),
                f"Unsupported entry {path}",
            )
            if entry.isdir():
                continue
            require(
                not set(path.parts).intersection(
                    {
                        ".git",
                        ".venv",
                        ".adc",
                        ".secrets",
                        "static",
                        "private",
                        "node_modules",
                        "__pycache__",
                    }
                )
                and path.suffix
                not in {".key", ".pem", ".pfx", ".p12", ".token", ".db", ".sqlite3", ".log", ".whl"}
                and path.name not in {"setup-code", "node.json", "enrollment.json", "created.json"}
                and not path.match("client_secret*.json")
                and (not path.name.startswith(".env") or path.name == ".env.example"),
                f"Unexpected release file {path}",
            )
            dest = target / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(archive.extractfile(entry).read())
            dest.chmod(0o755 if entry.mode & 0o111 else 0o644)
            files.append(path)
    return sorted(files)


def project_version(src):
    version = tomllib.loads((src / "pyproject.toml").read_text())["project"]["version"]
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:(a|b|rc)(\d+))?", version)
    require(match, "Expected a numbered ADC release")
    ui, stage, number = match.groups()
    if stage:
        ui += "-" + {"a": "alpha", "b": "beta", "rc": "rc"}[stage] + "." + number
    require(f'__version__ = "{version}"' in (src / "adc/__init__.py").read_text(), "Version mismatch")
    for name in ("package.json", "package-lock.json"):
        info = json.loads((src / "dashboard" / name).read_text())
        require(info["version"] == ui, f"Check version in {name}")
        if name == "package-lock.json":
            require(info["packages"][""]["version"] == ui, "Check dashboard lockfile root")
    return version


def source_zip(src, files, output, name):
    with zipfile.ZipFile(output / f"{name}-source.zip", "x") as z:
        for path in files:
            entry = zipfile.ZipInfo(f"{name}/{path.as_posix()}")
            entry.create_system = 3
            entry.external_attr = (src / path).stat().st_mode << 16
            z.writestr(
                entry, (src / path).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )


def runtime_inventory(src):
    data = json.loads(
        subprocess.check_output(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--format",
                "cyclonedx1.5",
                "--no-header",
            ],
            cwd=src,
        )
    )
    data.pop("serialNumber", None)
    data["metadata"].pop("timestamp", None)
    application = data["metadata"]["component"]
    application["type"] = "application"
    application["licenses"] = [{"license": {"id": "MIT"}}]
    graph = data["dependencies"]
    root = next(node for node in graph if node["ref"] == application["bom-ref"])
    packages = json.loads((src / "dashboard/package-lock.json").read_text())["packages"]
    direct = packages[""]["dependencies"]
    refs = {}
    for name in BUNDLED:
        entry = packages["node_modules/" + name]
        version = entry["version"]
        ref = f"pkg:npm/{quote(name)}@{version}"
        refs[name] = ref
        algorithm, encoded = entry["integrity"].split("-", 1)
        digest = base64.b64decode(encoded, validate=True)
        require(algorithm == "sha512" and len(digest) == 64, f"Check npm integrity for {name}")
        scope, _, package_name = name.rpartition("/")
        component = {
            "type": "library",
            "name": package_name,
            "version": version,
            "purl": ref,
            "bom-ref": ref,
            "licenses": [{"license": {"id": entry["license"]}}],
            "hashes": [{"alg": "SHA-512", "content": digest.hex()}],
        }
        if scope:
            component["group"] = scope
        data["components"].append(component)
    root["dependsOn"].extend(refs[name] for name in sorted(direct))
    for name, ref in refs.items():
        package = packages["node_modules/" + name]
        edges = set(package.get("dependencies", {}))
        require(edges <= refs.keys(), f"Review new transitive dependencies of {name}")
        edges.update(refs.keys() & package.get("peerDependencies", {}).keys())
        graph.append({"ref": ref, "dependsOn": [refs[dep] for dep in sorted(edges)]})
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def check_wheel(src, wheel, version):
    metadata = f"assistant_desk_core-{version}.dist-info"
    record = f"{metadata}/RECORD"
    expected = {str(p.relative_to(src)) for p in (src / "adc").rglob("*") if p.is_file()}
    expected.update(
        f"{metadata}/{p}"
        for p in ("METADATA", "WHEEL", "entry_points.txt", "licenses/LICENSE", "RECORD")
    )
    with zipfile.ZipFile(wheel) as z:
        names = z.namelist()
        require(len(names) == len(expected) and set(names) == expected, "Unexpected wheel contents")
        require(
            z.read(f"{metadata}/licenses/LICENSE") == (src / "LICENSE").read_bytes(),
            "MIT notice missing",
        )
        records = list(csv.reader(io.StringIO(z.read(record).decode())))
        require(len(records) == len(names) and {r[0] for r in records} == expected, "Incomplete RECORD")
        for path, digest, size in records:
            item = z.read(path)
            require(not stat.S_ISLNK(z.getinfo(path).external_attr >> 16), "Unexpected symbolic link")
            if path.startswith("adc/"):
                require((src / path).read_bytes() == item, f"Wheel file differs from input {path}")
            if path == record:
                require(not digest and not size, "RECORD must omit its own digest")
                continue
            actual = base64.urlsafe_b64encode(hashlib.sha256(item).digest()).rstrip(b"=").decode()
            require(digest == "sha256=" + actual and size == str(len(item)), f"Bad RECORD entry {path}")
        html = z.read("adc/static/index.html").decode()
        for extension in ("css", "js"):
            assets = re.findall(r'"/(assets/[^"]+\.' + extension + r')"', html)
            require(
                assets and all("adc/static/" + a in names for a in assets), f"Missing {extension} asset"
            )
        notices = z.read("adc/static/assets/third-party-licenses.txt")
        for name in BUNDLED:
            license_text = (src / "dashboard/node_modules" / name / "LICENSE").read_bytes()
            require(name.encode() + b"\n\n" + license_text in notices, f"Missing license for {name}")


def build(tree, work):
    src = work / "source"
    out = work / "artifacts"
    out.mkdir(parents=True)
    files = export_source(tree, src)
    version = project_version(src)
    name = f"assistant-desk-core-{version}"
    source_zip(src, files, out, name)
    subprocess.run(["gitleaks", "dir", "--redact", "--no-banner", "."], cwd=src, check=True)
    subprocess.run(
        ["npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit"], cwd=src / "dashboard", check=True
    )
    subprocess.run(["npm", "run", "build"], cwd=src / "dashboard", check=True)
    subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--no-header",
            "--no-annotate",
            "--format",
            "requirements.txt",
            "--output-file",
            str(out / f"runtime-{version}.txt"),
        ],
        cwd=src,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    (out / f"{name}.cdx.json").write_text(runtime_inventory(src))
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(work / "wheels")], cwd=src, check=True)
    wheel = out / f"assistant_desk_core-{version}-py3-none-any.whl"
    shutil.copyfile(work / "wheels" / wheel.name, wheel)
    check_wheel(src, wheel, version)
    unpacked = work / "unpacked"
    with zipfile.ZipFile(wheel) as z:
        z.extractall(unpacked)
    subprocess.run(["gitleaks", "dir", "--redact", "--no-banner", "."], cwd=unpacked, check=True)
    require(len(list(out.iterdir())) == 4, "Unexpected extra output")
    manifest = "".join(
        f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n"
        for file in sorted(out.iterdir())
    )
    (out / "SHA256SUMS").write_text(manifest)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="Build the index instead of HEAD")
    parser.add_argument(
        "--repeat", action="store_true", help="Check two independent builds for byte equality"
    )
    parser.add_argument("--out", required=True, type=Path, help="A new output directory")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Supply a new output path")
    os.environ.update(SOURCE_DATE_EPOCH="1577836800", TZ="UTC", PYTHONHASHSEED="0")
    rev = ["write-tree"] if args.staged else ["rev-parse", "HEAD^{tree}"]
    tree = subprocess.check_output(["git", *rev], cwd=ROOT, text=True).strip()
    print("Building Git tree", tree, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        out = build(tree, Path(tmp) / "first")
        if args.repeat:
            other = build(tree, Path(tmp) / "second")
            for artifact in out.iterdir():
                require(
                    artifact.read_bytes() == (other / artifact.name).read_bytes(),
                    f"Builds differ for {artifact.name}",
                )
            print("Both clean builds produced identical bytes.")
        shutil.copytree(out, args.out)
        print((out / "SHA256SUMS").read_text(), end="")


if __name__ == "__main__":
    main()
