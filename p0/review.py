"""Versioned P0 reviews shared by handwritten and recorded candidates."""
import json
import sqlite3
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .explore import READABLE


def present(value):
    return isinstance(value, str) and bool(value.strip())


def questions(case):
    """List actionable questions at the rule-review boundary."""
    if not isinstance(case, dict):
        return ["请按模板填写用例"]
    issues = []
    for key, label in (("title", "标题"), ("role", "角色"), ("preconditions", "前置条件"),
                       ("source", "材料来源")):
        if not present(case.get(key)):
            issues.append(f"请填写{label}")
    data = case.get("data")
    if not isinstance(data, dict) or any(not present(k) or not present(v) for k, v in data.items()):
        issues.append("请将测试数据填写为名称和值")
        data = {}
    steps = case.get("steps")
    if not isinstance(steps, list) or not steps:
        return issues + ["需要哪些业务步骤？"]
    for index, step in enumerate(steps, 1):
        prefix = f"步骤 {index}："
        if not isinstance(step, dict):
            issues.append(prefix + "请按模板填写业务操作")
            continue
        if not present(step.get("action")):
            issues.append(prefix + "业务操作是什么？")
        expected = step.get("expected")
        if not present(expected) or expected.strip() in {"待澄清", "待确认", "未知", "?"}:
            issues.append(prefix + "可核对的成功条件是什么？")
        claims = step.get("expected_sources", [])
        if not isinstance(claims, list):
            issues.append(prefix + "请按来源逐项列出预期依据")
        else:
            for claim in claims:
                if not isinstance(claim, dict) or not all(
                    present(claim.get(field)) for field in ("source", "expected")
                ):
                    issues.append(prefix + "请补全预期依据的来源与内容")
                elif present(expected) and claim["expected"].strip() != expected.strip():
                    issues.append(prefix + f"请澄清与「{claim['source']}」不一致的业务预期")
        if not present(step.get("source")):
            issues.append(prefix + "操作和预期来自哪份材料？")
        refs = step.get("data_refs")
        if not isinstance(refs, list) or any(not present(ref) for ref in refs):
            issues.append(prefix + "请填写引用的数据名列表，无引用时填 []")
        else:
            issues.extend(prefix + f"请补充引用的数据「{ref}」" for ref in refs if ref not in data)
        if "signal" in step:
            signal = step["signal"]
            if (not isinstance(signal, dict)
                    or signal.keys() not in ({"attribute", "source", "value"}, {"attribute", "source", "data_ref"})
                    or not present(signal.get("attribute")) or signal["attribute"] not in READABLE
                    or not present(signal.get("source"))):
                issues.append(prefix + "请提供可读属性、核对来源及唯一的精确值或数据引用")
            elif "value" in signal and not isinstance(signal["value"], str):
                issues.append(prefix + "属性精确值须为字符串")
            elif "data_ref" in signal and (not present(signal["data_ref"]) or signal["data_ref"] not in data
                                           or not isinstance(refs, list) or signal["data_ref"] not in refs):
                issues.append(prefix + "请绑定本步骤引用的测试数据名")
    return issues


class ReviewStore:
    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "reviews.sqlite3"
        with self.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS reviews
                (id TEXT, version INTEGER, state TEXT, payload TEXT,
                 PRIMARY KEY (id, version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS review_confirmations
                (id TEXT, version INTEGER, stage TEXT, reviewer TEXT, evidence_kind TEXT,
                 confirmed_at TEXT, PRIMARY KEY (id, version, stage))""")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, case):
        key = uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO reviews VALUES (?, 1, 'draft', ?)",
                       (key, json.dumps(case, ensure_ascii=False)))
        return key

    def get(self, key, version=None):
        with self.connection() as db:
            row = db.execute("""SELECT * FROM reviews WHERE id=?
                AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1""",
                             (key, version, version)).fetchone()
        if row is None:
            raise ValueError("找不到指定用例版本")
        return dict(id=key, version=row["version"], state=row["state"], case=json.loads(row["payload"]))

    def get_final(self, key, version):
        result = self.get(key, version)
        if result["state"] != "final":
            raise ValueError("此版本尚未定稿")
        return result

    def confirmations(self, key, version):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""SELECT stage, reviewer, evidence_kind,
                confirmed_at FROM review_confirmations WHERE id=? AND version=? ORDER BY rowid""",
                                                    (key, version))]

    def _advance(self, key, version, previous, state, stage, reviewer, evidence_kind):
        if not present(reviewer) or evidence_kind not in ("simulated", "human", "unspecified"):
            raise ValueError("请填写确认人及确认来源")
        with self.connection() as db:
            cursor = db.execute("""UPDATE reviews SET state=? WHERE id=? AND version=? AND state=?
                AND version=(SELECT MAX(version) FROM reviews WHERE id=?)""",
                                (state, key, version, previous, key))
            if cursor.rowcount != 1:
                raise ValueError("请打开最新版本并依次完成规则评审和全文评审")
            db.execute("INSERT INTO review_confirmations VALUES (?, ?, ?, ?, ?, ?)",
                       (key, version, stage, reviewer, evidence_kind,
                        datetime.now(timezone.utc).isoformat()))
        return self.get(key, version)

    def confirm_rules(self, key, version, reviewer="未登记", evidence_kind="unspecified"):
        issues = questions(self.get(key, version)["case"])
        if issues:
            raise ValueError("\n".join(issues))
        return self._advance(key, version, "draft", "rules_confirmed", "rules", reviewer, evidence_kind)

    def finalize(self, key, version, reviewer="未登记", evidence_kind="unspecified"):
        return self._advance(key, version, "rules_confirmed", "final", "full", reviewer, evidence_kind)


    def revise(self, key, version, case):
        next_version = version + 1
        with self.connection() as db:
            cursor = db.execute("""INSERT INTO reviews
                SELECT ?, ?, 'draft', ? WHERE ?=(SELECT MAX(version) FROM reviews WHERE id=?)""",
                                (key, next_version, json.dumps(case, ensure_ascii=False), version, key))
            if cursor.rowcount != 1:
                raise ValueError("用例已更新，请打开最新版本后再修改")
        return self.get(key, next_version)

    def versions(self):
        with self.connection() as db:
            return [dict(id=row["id"], version=row["version"], state=row["state"],
                         title=json.loads(row["payload"]).get("title", ""))
                    for row in db.execute("SELECT * FROM reviews ORDER BY rowid DESC")]
