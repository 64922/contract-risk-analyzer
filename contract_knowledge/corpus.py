"""从仓库内可核验来源快照与本地业务规则收集知识条目。"""
from hashlib import sha256
from pathlib import Path
import json
import re

CATEGORIES = ("law", "model_clause", "rule")
CONTRACT_TYPES = ("sale", "service", "lease", "common")
CATEGORY_FOCUS = {
    "payment": "核对付款期限、起算条件、预付款与分期比例、付款方式及是否遗漏付款约定。",
    "performance": "核对履行期限、履行地点、服务范围和起止日期等约定是否清楚可行。",
    "acceptance": "核对验收标准、验收程序和未经验收即视为合格的约定。",
    "breach": "核对违约责任是否被排除、违约金是否无上限以及责任范围是否合理。",
    "confidentiality": "核对保密范围、保密期限及披露限制是否明确。",
    "termination": "核对解除条件、通知义务和解除后的费用处理。",
    "dispute": "核对争议解决方式、机构是否明确以及仲裁与诉讼约定是否冲突。",
}
SEVERITY = {"high": "高", "medium": "中", "low": "低"}
TYPE_LABELS = {"sale": "买卖", "service": "服务", "lease": "租赁", "common": "通用"}
KEY_FIELDS = ("id", "category", "title", "version", "body", "contract_types",
              "applicable_conditions", "clause_anchor", "source")
SOURCE_FIELDS = ("publisher", "title", "url", "snapshot", "snapshot_sha256",
                 "retrieved_at", "summary")


def file_sha256(data: bytes) -> str:
    return sha256(data).hexdigest()


def read_sources_manifest(sources_dir: Path) -> dict:
    manifest = json.loads((sources_dir / "sources.json").read_text("utf-8"))
    if manifest.get("schema") != 1 or not manifest.get("retrieved_at") or not isinstance(manifest.get("sources"), dict):
        raise ValueError("知识来源清单 sources.json 格式无效")
    for source_id, meta in manifest["sources"].items():
        for field in ("publisher", "title", "version", "url", "snapshot", "retrieved_at", "summary", "usage"):
            if not isinstance(meta.get(field), str) or not meta[field].strip():
                raise ValueError(f"知识来源 {source_id} 缺少字段 {field}")
        if not (sources_dir / meta["snapshot"]).is_file():
            raise ValueError(f"知识来源快照缺失：{meta['snapshot']}")
    return manifest


def _source_object(meta: dict, snapshot_bytes: bytes) -> dict:
    return {
        "publisher": meta["publisher"],
        "title": meta["title"],
        "url": meta["url"],
        "snapshot": "sources/" + meta["snapshot"].lstrip("/"),
        "snapshot_sha256": file_sha256(snapshot_bytes),
        "retrieved_at": meta["retrieved_at"],
        "summary": meta["summary"],
    }


def validate_item(item: dict) -> None:
    for field in ("id", "category", "title", "version", "body", "applicable_conditions", "clause_anchor"):
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f"知识条目缺少字段 {field}")
    if item["category"] not in CATEGORIES:
        raise ValueError(f"未知知识分类：{item['category']}")
    types = item.get("contract_types")
    if not isinstance(types, list) or not types or any(value not in CONTRACT_TYPES for value in types):
        raise ValueError(f"知识条目 {item['id']} 合同类型无效")
    source = item.get("source")
    if not isinstance(source, dict):
        raise ValueError(f"知识条目 {item['id']} 缺少来源")
    for field in SOURCE_FIELDS:
        if field == "url":
            if field not in source or (source[field] is not None and not isinstance(source[field], str)):
                raise ValueError(f"知识条目 {item['id']} 来源 URL 无效")
        elif not isinstance(source.get(field), str) or not source[field].strip():
            raise ValueError(f"知识条目 {item['id']} 来源缺少字段 {field}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,80}", item["id"]):
        raise ValueError(f"知识条目 ID 无效：{item['id']}")


def _law_items(sources_dir: Path, sources_manifest: dict) -> list[dict]:
    items = []
    for source_id in ("civil-code-2020", "sme-payment-regulation-2025"):
        meta = sources_manifest["sources"][source_id]
        snapshot = json.loads((sources_dir / meta["snapshot"]).read_text("utf-8"))
        if snapshot.get("source_id") != source_id:
            raise ValueError(f"来源快照标识不一致：{source_id}")
        snapshot_bytes = (sources_dir / meta["snapshot"]).read_bytes()
        source = _source_object(meta, snapshot_bytes)
        for entry in snapshot.get("entries", []):
            item = {
                "id": entry["id"],
                "category": "law",
                "title": entry["title"],
                "version": meta["version"],
                "body": entry["text"],
                "contract_types": entry["contract_types"],
                "applicable_conditions": entry["applicable_conditions"],
                "clause_anchor": entry["anchor"],
                "source": dict(source),
            }
            validate_item(item)
            items.append(item)
    return items


def _model_clause_items(sources_dir: Path, sources_manifest: dict) -> list[dict]:
    from contract_corpus.official import SOURCES, TEXT_SHA256, source_text

    clauses = json.loads((sources_dir / "contracts/clauses.json").read_text("utf-8"))["clauses"]
    items = []
    for clause in clauses:
        source_id = clause["source_id"]
        meta = sources_manifest["sources"][source_id]
        raw = (sources_dir / meta["snapshot"]).read_bytes()
        text = source_text(raw)
        if file_sha256(text.encode("utf-8")) != TEXT_SHA256[source_id]:
            raise ValueError(f"示范文本快照正文摘要不匹配：{source_id}")
        lines = text.splitlines()
        numbers = clause["lines"]
        if not numbers or any(not isinstance(number, int) or number < 0 or number >= len(lines) for number in numbers):
            raise ValueError(f"示范条款行号超出范围：{clause['id']}")
        body = "\n".join(lines[number] for number in numbers)
        if not body.strip():
            raise ValueError(f"示范条款正文为空：{clause['id']}")
        if SOURCES[source_id]["file"] != Path(meta["snapshot"]).name:
            raise ValueError(f"示范文本来源快照不匹配：{source_id}")
        item = {
            "id": clause["id"],
            "category": "model_clause",
            "title": clause["title"],
            "version": meta["version"],
            "body": body,
            "contract_types": clause["contract_types"],
            "applicable_conditions": clause["applicable_conditions"],
            "clause_anchor": clause["anchor"],
            "source": _source_object(meta, raw),
        }
        validate_item(item)
        items.append(item)
    return items


def _parse_rule_docs(text: str) -> tuple[dict[str, tuple[str, str, str]], dict[str, str]]:
    numeric = {}
    scopes = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or line.startswith("| ---"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 3:
            match = re.match(r"([A-Z]{2,4}-\d{2})\s+(.+)", cells[0])
            if match and cells[1] and cells[2] and not cells[1].startswith("判定"):
                numeric[match[1]] = (match[2], cells[1], cells[2])
        if len(cells) == 2:
            pairs = re.findall(r"([A-Z]{2,4}-\d{2})\s+([^，。]+)", cells[1])
            for rule_id, title in pairs:
                scopes[rule_id] = f"{cells[0]}：{title.strip()}"
    return numeric, scopes


def _rule_items(repo_root: Path, sources_manifest: dict) -> tuple[list[dict], dict[str, bytes]]:
    import sys

    root = str(repo_root.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    from backend.rule_catalog import ALL, MISSING_RULES, TEXT_RULES, VERSION as RULES_VERSION
    from backend.rule_checks import COMPLEX_RULES

    docs_path = repo_root / "docs/risk-rules.md"
    catalog_path = repo_root / "backend/rule_catalog.py"
    checks_path = repo_root / "backend/rule_checks.py"
    docs_text = docs_path.read_text("utf-8")
    numeric, scopes = _parse_rule_docs(docs_text)
    rules = [item.rule for item in TEXT_RULES] + [rule for rule, _check, _model in COMPLEX_RULES] + [
        item.rule for item in MISSING_RULES
    ]
    if len({rule.id for rule in rules}) != len(rules):
        raise ValueError("本地规则编号存在重复")
    snapshot_bytes = docs_path.read_bytes()
    rule_files = {
        "sources/rules/risk-rules.md": snapshot_bytes,
        "sources/rules/rule_catalog.py": catalog_path.read_bytes(),
        "sources/rules/rule_checks.py": checks_path.read_bytes(),
    }
    retrieved_at = sources_manifest["retrieved_at"]
    items = []
    for rule in rules:
        if set(rule.types) == set(ALL):
            contract_types = ["common"]
        else:
            contract_types = [kind for kind in ("sale", "service", "lease") if kind in rule.types]
            if not contract_types:
                raise ValueError(f"规则 {rule.id} 未覆盖受支持的合同类型")
        type_label = "、".join(TYPE_LABELS[kind] for kind in contract_types)
        role_condition = ""
        if rule.party == "payer":
            role_condition = "需先确认付款方业务角色；"
        elif rule.party == "recipient":
            role_condition = "需先确认收款方业务角色；"
        elif rule.party == "counterparty":
            role_condition = "按条文指向的相对方判断；"
        applicable = f"适用于{type_label}合同；{role_condition}阈值和等级用于人工复核，不是法定标准。"
        parts = [
            f"规则编号 {rule.id}，核对项：{rule.title}。",
            f"核对要点：{CATEGORY_FOCUS.get(rule.category, '')}",
            f"适用合同类型：{type_label}；风险等级参考：{SEVERITY.get(rule.severity, rule.severity)}。",
        ]
        if rule.id in numeric:
            _label, judgment, basis = numeric[rule.id]
            parts.append(f"核对口径：{judgment}。")
            parts.append(f"业务依据：{basis}")
        else:
            hint = scopes.get(rule.id, "")
            if hint:
                parts.append(f"清单范围：{hint}。")
            parts.append("核对合同条款是否出现该规则标题所述情形，或是否缺少相应约定；缺失项的检查范围和证据以规则引擎结果为准。")
        parts.append(f"业务来源：{rule.source}。")
        item = {
            "id": "rule-" + rule.id.lower(),
            "category": "rule",
            "title": f"{rule.id} · {rule.title}",
            "version": RULES_VERSION,
            "body": "\n".join(parts),
            "contract_types": contract_types,
            "applicable_conditions": applicable,
            "clause_anchor": f"规则 {rule.id}（{rule.category}）",
            "source": {
                "publisher": "契衡项目",
                "title": "契衡签约前业务核对清单与本地规则声明",
                "url": None,
                "snapshot": "sources/rules/risk-rules.md",
                "snapshot_sha256": file_sha256(snapshot_bytes),
                "retrieved_at": retrieved_at,
                "summary": "本地业务核对清单与可执行规则声明；规则阈值属业务复核线，不构成法律意见。",
            },
        }
        validate_item(item)
        items.append(item)
    return items, rule_files


def collect_items(sources_dir: Path, repo_root: Path) -> tuple[list[dict], dict[str, bytes]]:
    """返回知识条目与需写入版本目录的来源/规则快照字节。"""
    sources_dir = Path(sources_dir)
    repo_root = Path(repo_root)
    sources_manifest = read_sources_manifest(sources_dir)
    items = []
    items.extend(_law_items(sources_dir, sources_manifest))
    items.extend(_model_clause_items(sources_dir, sources_manifest))
    rule_items, rule_files = _rule_items(repo_root, sources_manifest)
    items.extend(rule_items)

    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("知识条目 ID 存在重复")
    files: dict[str, bytes] = {}
    for path in sorted(sources_dir.rglob("*")):
        if path.is_file() and path.name != "README.md":
            files["sources/" + path.relative_to(sources_dir).as_posix()] = path.read_bytes()
    files.update(rule_files)
    return items, files


def source_records(sources_dir: Path, files: dict[str, bytes]) -> list[dict]:
    """生成 manifest 中可核验的来源与规则快照记录。"""
    sources_manifest = read_sources_manifest(Path(sources_dir))
    records = []
    for source_id, meta in sources_manifest["sources"].items():
        snapshot = "sources/" + meta["snapshot"].lstrip("/")
        records.append({
            "id": source_id,
            "publisher": meta["publisher"],
            "title": meta["title"],
            "version": meta["version"],
            "retrieved_at": meta["retrieved_at"],
            "snapshot": snapshot,
            "sha256": file_sha256(files[snapshot]),
        })
    for source_id, relative, title in (
        ("rules-local-rules-1", "sources/rules/risk-rules.md", "契衡签约前业务核对清单 v1"),
        ("rule-catalog", "sources/rules/rule_catalog.py", "本地规则声明代码快照"),
        ("rule-checks", "sources/rules/rule_checks.py", "本地复杂规则检查代码快照"),
    ):
        records.append({
            "id": source_id,
            "publisher": "契衡项目",
            "title": title,
            "version": "local-rules-1",
            "retrieved_at": sources_manifest["retrieved_at"],
            "snapshot": relative,
            "sha256": file_sha256(files[relative]),
        })
    covered = {record["snapshot"] for record in records}
    for relative in sorted(files):
        if relative.startswith("sources/") and relative not in covered:
            records.append({
                "id": "snapshot:" + relative,
                "publisher": "契衡项目",
                "title": relative.removeprefix("sources/"),
                "version": "knowledge-source-snapshots-v1",
                "retrieved_at": sources_manifest["retrieved_at"],
                "snapshot": relative,
                "sha256": file_sha256(files[relative]),
            })
    return records


def document_text(item: dict) -> str:
    """供 BM25 与向量编码使用的统一检索文本。"""
    return "\n".join([
        item["title"], item["clause_anchor"], item["body"],
        item["applicable_conditions"], item["source"]["title"],
    ])
