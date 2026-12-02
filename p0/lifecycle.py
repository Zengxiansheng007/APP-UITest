"""Manage isolated copies of installed APP and Web skills with pinned execution."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4

from .install import DEPENDENCIES, IGNORE, diagnose, inventory, read, require_file, save, sha


def fingerprint(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def safe_path(base, rel):
    rel = Path(rel)
    if rel.anchor or ".." in rel.parts:
        raise ValueError(f"安装相对路径无效 {rel}")
    target = base / rel
    if target.resolve() != target.absolute():
        raise ValueError(f"安装路径含链接 {target}")
    return target


def copy_tree(src, dst):
    for item in [src, *src.rglob("*")]:
        if item.resolve() != item.absolute():
            raise ValueError(f"安装来源含链接 {item}")
    shutil.copytree(src, dst, ignore=IGNORE)


@contextmanager
def transaction(host, platform, *, create=False, write=False):
    if platform not in ("app", "web"):
        raise ValueError("请选择 app 或 web")
    host = Path(host).resolve()
    # Packaged Windows applications can supply a long sandbox temp root. Keep room
    # for the revision directory and the nested files shipped in a Skill.
    if os.name == "nt" and len(str(host)) > 100 and not str(host).startswith("\\\\?\\"):
        windows = str(host)
        host = Path("\\\\?\\UNC\\" + windows[2:] if windows.startswith("\\\\") else "\\\\?\\" + windows)
    base = safe_path(host, ".p0-releases/" + platform)
    dbpath = safe_path(base, "versions.sqlite3")
    if create:
        base.mkdir(parents=True, exist_ok=True)
    elif not dbpath.is_file():
        raise ValueError(f"尚未安装 {platform} {dbpath}")
    with closing(sqlite3.connect(dbpath, timeout=5)) as db:
        db.execute("BEGIN EXCLUSIVE" if write else "BEGIN")  # Runs pin their revision until the child exits.
        if create:
            db.execute("CREATE TABLE IF NOT EXISTS revisions (id TEXT PRIMARY KEY, files TEXT, entries TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS selection (singleton INTEGER PRIMARY KEY, id TEXT)")
            init_pins(db)
        try:
            yield base, db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def current(db):
    row = db.execute("SELECT id FROM selection WHERE singleton=1").fetchone()
    if not row:
        raise ValueError("平台未安装")
    return row[0]


def init_pins(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pins
               (kind TEXT, root TEXT, identity TEXT, revision TEXT, state TEXT,
                PRIMARY KEY (kind, root, identity))""")


def pin_key(kind, body, identity):
    root = Path(body["root"])
    if not root.is_absolute():
        raise ValueError("跨调用业务须指定试点绝对路径 root")
    return kind, os.path.normcase(str(root.resolve())), str(identity)


def continuation(name, body):
    action = body.get("action")
    routed = name in ("app-uitest", "android-p0-workbench")
    if (routed or name == "app-explore") and body.get("attempt") and action in ("reply","refine","propose","recheck"):
        return pin_key("explore", body, body["attempt"])
    if (routed or name == "test-case-authoring") and body.get("id") and action in ("confirm_rules","confirm_full","revise","open"):
        return pin_key("review", body, body["id"])


def remember(db, body, response, revision):
    result = response.get("result")
    if (response.get("status") != "returned" or not isinstance(result, dict)
            or not body.get("root") or body.get("action") == "open"):
        return
    if response.get("entry") == "app-explore" and result.get("attempt"):
        key = pin_key("explore", body, result["attempt"])
        state = "complete" if result["status"] in ("passed","failed","blocked") else "open"
    elif response.get("entry") in ("test-case-authoring","app-handoff") and result.get("state") and result.get("id"):
        key = pin_key("review", body, result["id"])
        state = "complete" if result["state"] == "final" else "open"
    else:
        return
    db.execute("INSERT OR REPLACE INTO pins VALUES(?,?,?,?,?)", (*key, revision, state))


def record(db, base, revision):
    row = db.execute("SELECT files,entries FROM revisions WHERE id=?", (revision,)).fetchone()
    if not row:
        raise ValueError(f"没有历史安装版本 {revision}")
    return safe_path(base, revision), json.loads(row[0]), json.loads(row[1])


def web_entries(root):
    entries = {}
    for skill in (root / "skills").iterdir():
        if not (skill / "SKILL.md").is_file():
            continue
        files = inventory(skill, skill)
        entries[skill.name] = dict(path=f"skills/{skill.name}", version="sha256:" + fingerprint(files))
    for name in {dep for group in DEPENDENCIES.values() for dep in group} | {"ui-test"}:
        if name not in entries:
            raise ValueError(f"Web 缺少 {name} {root / 'skills' / name}")
    return entries


def app_entries(root):
    report = diagnose(root)
    if not report["ok"]:
        raise ValueError(str(report))
    release = read(root / "p0/release.json")
    locks = read(root / release["installation_lock"])
    entries = {key: dict(path=str(Path(row["skill"]).parent.as_posix()), version=row["version"])
               for key, row in release["entries"].items()}
    for key, value in locks["upstream"].items():
        entries[key] = dict(path=value["location"], version=value["version"])
    root_skill = release.get("root_skill", release["owner"])
    entries[root_skill] = dict(path=f".agents/skills/{root_skill}", version=release["version"])
    return entries


@contextmanager
def stage(base):
    target = base / uuid4().hex
    target.mkdir()
    try:
        yield target
    except BaseException:
        shutil.rmtree(target)
        raise


def register(db, target, platform, release_labels=None):
    entries = (app_entries if platform == "app" else web_entries)(target)
    for key, label in (release_labels or {}).items():
        entries[key]["release_label"] = label
    files = inventory(target, target)
    db.execute("INSERT INTO revisions VALUES(?,?,?)", (target.name, json.dumps(files), json.dumps(entries)))
    db.execute("INSERT OR REPLACE INTO selection VALUES(1,?)", (target.name,))
    return dict(platform=platform, revision=target.name, path=str(target), entries=entries)


def seed(host, platform, source):
    source = Path(source).resolve(strict=True)
    if Path(host).resolve().is_relative_to(source):
        raise ValueError("安装目标必须独立于源目录")
    with transaction(host, platform, create=True, write=True) as (base, db):
        if db.execute("SELECT 1 FROM selection").fetchone():
            raise ValueError("目标平台已经安装")
        if db.execute("SELECT 1 FROM revisions").fetchone():
            raise ValueError("上次卸载清理尚未完成，请重试 uninstall")
        with stage(base) as target:
            if platform == "app":
                for name in ("p0", "private", ".agents", "examples"):
                    copy_tree(source / name, target / name)
                shutil.copy2(safe_path(source, "LICENSE"), target)
            else:
                copy_tree(source / "skills", target / "skills")
            return register(db, target, platform)


def copy_owned(source, dest, files):
    for relative, digest in files.items():
        original = safe_path(source, relative)
        require_file(original, digest)
        target = safe_path(dest, relative)
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(original, target)


def upgrade(host, platform, name, package, version):
    """Read replacement files from an explicit package. APP adapters may supply entry.py."""
    package = Path(package).resolve(strict=True)
    if not re.fullmatch(r"[\w.-]{1,100}", version):
        raise ValueError("无效版本号")
    with transaction(host, platform, write=True) as (base, db):
        old, files, entries = record(db, base, current(db))
        if name not in entries or name in {"ui-test", "app-uitest", "app-ui-test"}:
            raise ValueError(f"请选择本端子 Skill {name}")
        if not (package / "SKILL.md").is_file() or f"name: {name}" not in (package / "SKILL.md").read_text(encoding="utf-8-sig").splitlines():
            raise ValueError(f"包名称不符 {name} {package}")
        with stage(base) as target:
            copy_owned(old, target, files)
            rel = entries[name]["path"]
            destination = safe_path(target, rel)
            shutil.rmtree(destination)
            copy_tree(package, destination)
            if platform == "app":
                release = read(target / "p0/release.json")
                lock_file = target / release["installation_lock"]
                lock = read(lock_file)
                if name in lock["upstream"]:
                    from .install import REQUIRED
                    for sub in REQUIRED[name]:
                        if not (destination / sub).is_file():
                            raise ValueError(f"缺少 {name} {sub}")
                    digests = inventory(destination, destination)
                    lock["upstream"][name] = dict(location=rel, files=digests,
                                                   source=str(package), version="sha256:" + fingerprint(digests))
                else:
                    entry = release["entries"][name]
                    if (destination / "entry.py").is_file():
                        module = safe_path(target, "p0/" + entry["module"] + ".py")
                        (destination / "entry.py").replace(module)
                        compile(module.read_bytes(), str(module), "exec")
                        lock["files"][module.relative_to(target).as_posix()] = sha(module)
                    lock["files"] = {k: v for k, v in lock["files"].items() if not k.startswith(rel + "/")}
                    lock["files"].update(inventory(destination, target))
                if name in release["entries"]:
                    release["entries"][name]["version"] = version
                save(target / "p0/release.json", release)
                lock["files"]["p0/release.json"] = sha(target / "p0/release.json")
                save(lock_file, lock)
            labels = {key: row["release_label"] for key, row in entries.items() if "release_label" in row}
            return register(db, target, platform, {**labels, name: version})


def check(root, files, entries, name):
    if name not in entries:
        raise ValueError(f"未登记入口 {name}")
    bindings = {}
    for dep in dict.fromkeys([name, *DEPENDENCIES.get(name, [])]):
        row = entries[dep]
        directory = safe_path(root, row["path"])
        actual = inventory(directory, directory)
        prefix = row["path"] + "/"
        expected = {key[len(prefix):]: value for key, value in files.items() if key.startswith(prefix)}
        if not expected or actual != expected:
            raise ValueError(f"{name} 需要 {dep} {row['version']}，安装文件缺失或摘要不符 {directory}")
        bindings[dep] = dict(**row, location=str(directory), sha256=fingerprint(actual))
    return bindings


def run(host, platform, name, args, script=None, revision=None):
    if platform == "app" and name in ("APP-UI-TEST", "app-ui-test"):
        name = "app-uitest"  # Resume operations using the entry registered by their original revision.
    with transaction(host, platform, write=platform == "app") as (base, db), tempfile.TemporaryDirectory() as temp:
        selected = current(db)
        body = {}
        if platform == "app" and args:
            if len(args) != 2 or args[0] != "--request" or not Path(args[1]).is_absolute():
                raise ValueError("APP 请求须使用 --request 和 JSON 绝对路径")
            raw = Path(args[1]).read_bytes()
            saved = Path(temp) / "request.json"
            saved.write_bytes(raw)  # Bind routing and the child invocation to the same request bytes.
            args = ["--request", str(saved)]
            request = json.loads(raw)
            if isinstance(request, dict):
                body = request.get("input", {}) if name in ("app-uitest","android-p0-workbench") else request
                if not isinstance(body, dict):
                    body = {}
            if body.get("root") and not Path(body["root"]).is_absolute():
                raise ValueError("隔离运行须使用试点绝对路径 root")
            init_pins(db)  # Upgrade managers can read installations created before the pin table existed.
            key = continuation(name, body)
            if key:
                row = db.execute("SELECT revision,state FROM pins WHERE kind=? AND root=? AND identity=?", key).fetchone()
                if row and (row[1] == "stopped" or (revision and revision != row[0])):
                    raise ValueError(f"在途操作 {key[2]} 已停止或修订不符；启动修订 {row[0]}")
                if row and row[1] == "complete" and body.get("action") == "open" and not db.execute(
                        "SELECT 1 FROM revisions WHERE id=?", (row[0],)).fetchone():
                    pass  # Completed business records survive platform removal and can be reopened read-only.
                elif row:
                    revision = row[0]
                elif not revision and body.get("action") != "open":
                    raise ValueError("缺少此次操作的启动修订，请核对原安装后显式指定 --revision")
        revision = revision or selected
        root, files, entries = record(db, base, revision)
        if platform == "app" and name == "app-uitest" and "app-ui-test" in entries:
            name = "app-ui-test"
        bindings = check(root, files, entries, name)
        if platform == "app":
            if script:
                raise ValueError("APP 使用 invoke 入口")
            command = [sys.executable, "-B", "-s", "-m", "p0", "invoke", name, *args]
        else:
            if not script:
                raise ValueError("请提供 Web 子 Skill 清单内脚本相对路径")
            executable = safe_path(Path(bindings[name]["location"]), script)
            expected = files.get(executable.relative_to(root).as_posix())
            if executable.suffix != ".py" or not expected:
                raise ValueError(f"未登记 Web 脚本 {executable}")
            require_file(executable, expected)
            command = [sys.executable, "-B", "-s", str(executable), *args]
        env = os.environ.copy()
        for key in ("PYTHONHOME", "PYTHONPATH", "UI_TEST_SUITE"):
            env.pop(key, None)
        env.update(CODEX_HOME=str(root), PYTHONUTF8="1", PYTHONNOUSERSITE="1")
        if platform == "web":
            env.update(UI_TEST_SUITE=str(root / "skills/ui-test"), PYTHONPATH=str(root / "skills/ui-test/scripts"))
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, encoding="utf8", errors="replace")
        if platform == "app" and body and result.returncode == 0:
            remember(db, body, json.loads(result.stdout), revision)
        return dict(revision=revision, bindings=bindings, exit=result.returncode, stdout=result.stdout, stderr=result.stderr)


def rollback(host, platform, revision):
    with transaction(host, platform, write=True) as (base, db):
        current(db)
        root, files, entries = record(db, base, revision)
        for rel, digest in files.items():
            require_file(safe_path(root, rel), digest)
        for name in entries:
            check(root, files, entries, name)  # Apply the same entry and dependency checks as run before activation.
        db.execute("UPDATE selection SET id=? WHERE singleton=1", (revision,))
        return dict(revision=revision, entries=entries)


def history(host, platform):
    with transaction(host, platform) as (_, db):
        selected = current(db)
        return dict(selected=selected, revisions=[r[0] for r in db.execute("SELECT id FROM revisions ORDER BY rowid")])


def uninstall(host, platform):
    """Remove immutable installation files only. Foreign or changed material survives."""
    # Retire the pointer before touching payloads. A locked file leaves retryable, inactive revisions.
    with transaction(host, platform, write=True) as (base, db):
        db.execute("DELETE FROM selection")
        init_pins(db)
        db.execute("UPDATE pins SET state='stopped' WHERE state='open'")
    with transaction(host, platform, write=True) as (base, db):
        if db.execute("SELECT 1 FROM selection").fetchone():
            raise ValueError("已有新安装，停止清理")
        stopped = [dict(identity=identity, revision=revision) for identity, revision in
                   db.execute("SELECT identity,revision FROM pins WHERE state='stopped'")]
        preserved = []
        for revision, raw in db.execute("SELECT id,files FROM revisions"):
            root = safe_path(base, revision)
            owned_dirs = {root}
            for rel, digest in json.loads(raw).items():
                path = safe_path(root, rel)
                owned_dirs.update(parent for parent in path.parents if parent.is_relative_to(root))
                if path.is_file() and sha(path) == digest:
                    path.unlink()
                elif path.exists():
                    preserved.append(str(path))
            for folder in sorted(owned_dirs, key=lambda p: len(p.parts), reverse=True):
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
        db.execute("DELETE FROM revisions")
        return dict(platform=platform, uninstalled=True, changed_files_preserved=preserved, stopped=stopped)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    parser.add_argument("platform", choices=("app", "web"))
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("seed").add_argument("source")
    update = sub.add_parser("upgrade")
    for key in ("name", "package", "version"):
        update.add_argument(key)
    sub.add_parser("rollback").add_argument("revision")
    sub.add_parser("uninstall")
    sub.add_parser("history")
    command = sub.add_parser("run")
    command.add_argument("--script")
    command.add_argument("--revision")
    command.add_argument("name")
    command.add_argument("args", nargs=argparse.REMAINDER)
    args = vars(parser.parse_args())
    action = args.pop("action")
    try:
        result = {"seed": seed, "upgrade": upgrade, "rollback": rollback, "uninstall": uninstall,
                  "history": history, "run": run}[action](**args)
    except (OSError, ValueError, sqlite3.Error, KeyError) as exc:
        result = dict(exit=1, error=str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return result.get("exit", 0)


if __name__ == "__main__":
    raise SystemExit(main())
