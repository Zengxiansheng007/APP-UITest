"""Build an independent APP project from the selected upstream release directories."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
DEPENDENCIES = {"test-point-discovery": ["test-point-discovery", "archify"],
                "test-case-authoring": ["test-case-authoring", "test-grill-me"]}
REQUIRED = {"test-point-discovery": ["scripts/check_outline.py", "scripts/review_bundle.py"],
            "test-case-authoring": ["scripts/formal_human_view.py"],
            "archify": [], "test-grill-me": []}
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", ".pytest_cache")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(folder, base):
    return {p.relative_to(base).as_posix(): sha(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}


def install(dest, upstream):
    dest = Path(dest).resolve()
    upstream = Path(upstream).resolve(strict=True)
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "app"
        for part in ("p0", "examples"):
            shutil.copytree(SOURCE / part, stage / part, ignore=IGNORE)
        shutil.copy2(SOURCE / "LICENSE", stage)
        release_file = stage / "p0/release.json"
        release = read(release_file)
        platform = [release["root_skill"], *(k for k in release["entries"] if k.startswith("app-"))]
        for name in [*platform, "android-p0-workbench"]:
            rel = Path(".agents/skills") / name
            shutil.copytree(SOURCE / rel, stage / rel, ignore=IGNORE)
        locks = {}
        for name in sorted({item for group in DEPENDENCIES.values() for item in group}):
            source = upstream / name
            target = stage / "private/upstream" / name
            if f"name: {name}" not in (source / "SKILL.md").read_text(encoding="utf-8-sig").splitlines():
                raise ValueError(f"upstream identity mismatch: {source}")
            for rel in REQUIRED[name]:
                if not (source / rel).is_file():
                    raise FileNotFoundError(source / rel)
            shutil.copytree(source, target, ignore=IGNORE)
            files = inventory(target, target)
            fingerprint = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
            locks[name] = dict(version="sha256:" + fingerprint, source=str(source),
                               location=target.relative_to(stage).as_posix(), files=files)
        for name in DEPENDENCIES:
            release["entries"][name]["skill"] = f"private/upstream/{name}/SKILL.md"
        # Keep the Android adapter instructions private alongside the selected common package.
        adapter = stage / "private/android-authoring.md"
        shutil.copy2(SOURCE / ".agents/skills/test-case-authoring/SKILL.md", adapter)
        release["installation_lock"] = "p0/install-lock.json"
        save(release_file, release)
        lock = dict(schema="app.install.v1", version=release["version"], platform_entries=platform,
                    dependencies=DEPENDENCIES, upstream=locks, files=inventory(stage / "p0", stage))
        lock["files"].update(inventory(stage / ".agents", stage))
        lock["files"][adapter.relative_to(stage).as_posix()] = sha(adapter)
        save(stage / "p0/install-lock.json", lock)
        stage.rename(dest)
    return dest


def require_file(path, expected):
    if not path.is_file() or sha(path) != expected:
        raise ValueError(f"缺失或摘要不符 {path}，需要 sha256:{expected}")


def resolve_entry(base, name, release):
    lock = read(base / release["installation_lock"])
    entry = release["entries"].get(name, {})
    skill = entry.get("skill", f".agents/skills/{name}/SKILL.md")
    required = ["p0/release.json"]
    if name not in DEPENDENCIES:
        required.append(skill)
    if "module" in entry:
        required.append("p0/" + entry["module"] + ".py")
    if name == "test-case-authoring":
        required.append("private/android-authoring.md")
    for rel in required:
        require_file(base / rel, lock["files"][rel])
    resolved = {}
    for dep in lock["dependencies"].get(name, []):
        item = lock["upstream"][dep]
        location = base / item["location"]
        for rel, digest in item["files"].items():
            require_file(location / rel, digest)
        resolved[dep] = dict(version=item["version"], path=str(location))
    return resolved


def diagnose(base):
    base = Path(base).resolve()
    release = read(base / "p0/release.json")
    lock = read(base / release["installation_lock"])
    entries = {}
    for name in [release.get("root_skill", release["owner"]), *release["entries"]]:
        try:
            deps = resolve_entry(base, name, release)
            path = release["entries"].get(name, {}).get("skill", f".agents/skills/{name}/SKILL.md")
            entries[name] = dict(path=str(base / path), version=release["entries"].get(name, release)["version"],
                                 dependencies=deps)
        except (OSError, KeyError, ValueError) as exc:
            entries[name] = dict(error=str(exc))
    errors = []
    for rel, digest in lock["files"].items():
        try:
            require_file(base / rel, digest)
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    return dict(platform_entries=lock["platform_entries"], entries=entries, errors=errors,
                ok=not errors and all("error" not in x for x in entries.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dest", type=Path)
    mode.add_argument("--diagnose", type=Path)
    parser.add_argument("--upstream", type=Path)
    args = parser.parse_args()
    if args.dest and not args.upstream:
        parser.error("--dest requires --upstream")
    try:
        result = diagnose(args.diagnose or install(args.dest, args.upstream))
    except (OSError, KeyError, ValueError) as exc:
        result = dict(ok=False, error=str(exc))
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf8") + b"\n")
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
