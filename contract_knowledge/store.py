"""版本化知识库与索引产物的清单校验和读取。"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from .corpus import CATEGORIES, CONTRACT_TYPES, validate_item
from .errors import IndexCorruptError, IndexMissingError, SourceInvalidError

KNOWLEDGE_SCHEMA = 1
INDEX_SCHEMA = 1
VERSION_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
REQUIRED_ITEM_FIELDS = (
    "id", "category", "title", "version", "body", "contract_types",
    "applicable_conditions", "clause_anchor", "source",
)


def canonical_json_bytes(payload) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()


def check_version_name(version: str) -> None:
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise ValueError("知识库版本名只能包含小写字母、数字、点、下划线和连字符")


def _within(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "\\")):
        raise IndexCorruptError("知识库清单包含无效的相对文件路径。")
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise IndexCorruptError("知识库清单包含越界文件路径。") from None
    return candidate


def _read_json(path: Path, kind: str):
    try:
        raw = path.read_bytes()
    except OSError:
        raise IndexMissingError(f"{kind}文件缺失，请重新构建知识库版本后重试。") from None
    try:
        return raw, json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise IndexCorruptError(f"{kind} JSON 损坏或格式无效，请重新构建知识库版本。") from None


@dataclass(frozen=True)
class VerifiedVersion:
    storage: Path
    version: str
    knowledge_dir: Path
    index_dir: Path
    items: tuple
    tokens: tuple
    knowledge_manifest: dict
    knowledge_manifest_sha256: str
    index_manifest: dict
    index_manifest_sha256: str


def verify_version(storage_root: Path, version: str) -> VerifiedVersion:
    check_version_name(version)
    storage = Path(storage_root)
    knowledge_dir = storage / "knowledge" / version
    index_dir = storage / "indexes" / version
    knowledge_manifest_path = knowledge_dir / "manifest.json"
    index_manifest_path = index_dir / "manifest.json"
    if not knowledge_dir.is_dir() or not knowledge_manifest_path.is_file():
        raise IndexMissingError("未找到知识库版本或清单，请先构建知识库后重试。")
    if not index_dir.is_dir() or not index_manifest_path.is_file():
        raise IndexMissingError("知识库索引缺失，请先构建知识库索引后重试。")

    manifest_bytes, manifest = _read_json(knowledge_manifest_path, "知识库清单")
    knowledge_manifest_sha256 = sha256_bytes(manifest_bytes)
    if not isinstance(manifest, dict) or manifest.get("schema") != KNOWLEDGE_SCHEMA:
        raise IndexCorruptError("知识库清单结构版本无效。")
    if manifest.get("kind") != "contract_knowledge" or manifest.get("version") != version:
        raise IndexCorruptError("知识库清单与请求的版本不一致。")
    files = manifest.get("files")
    items_sha = manifest.get("items_sha256")
    if not isinstance(files, dict) or not files or not isinstance(items_sha, str):
        raise IndexCorruptError("知识库清单缺少文件摘要记录。")
    if files.get("items.json") != items_sha:
        raise IndexCorruptError("知识库条目摘要记录不一致。")
    if not isinstance(manifest.get("sources"), list) or not manifest["sources"]:
        raise SourceInvalidError("知识库清单缺少来源快照记录。")

    source_map = {}
    for record in manifest["sources"]:
        if not isinstance(record, dict) or not {"id", "snapshot", "sha256", "version"} <= set(record):
            raise SourceInvalidError("知识库来源记录不完整。")
        if record["snapshot"] in source_map:
            raise SourceInvalidError("知识库来源快照记录重复。")
        source_map[record["snapshot"]] = record

    # 先验证所有知识文件（含来源快照）的摘要
    for relative, expected in files.items():
        path = _within(knowledge_dir, relative)
        if relative.startswith("sources/"):
            if not path.is_file():
                raise SourceInvalidError(f"知识库来源快照缺失：{relative}")
            if sha256_bytes(path.read_bytes()) != expected:
                raise SourceInvalidError(f"知识库来源快照摘要不匹配：{relative}")
            record = source_map.get(relative)
            if record is None or record["sha256"] != expected:
                raise SourceInvalidError(f"知识库来源记录与文件摘要不一致：{relative}")
        else:
            if not path.is_file():
                raise IndexCorruptError(f"知识库文件缺失：{relative}")
            if sha256_bytes(path.read_bytes()) != expected:
                raise IndexCorruptError(f"知识库文件摘要不匹配：{relative}")

    items_path = _within(knowledge_dir, "items.json")
    try:
        items_payload = json.loads(items_path.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise IndexCorruptError("知识库条目文件损坏。") from None
    if (not isinstance(items_payload, dict) or items_payload.get("schema") != KNOWLEDGE_SCHEMA
            or items_payload.get("version") != version or not isinstance(items_payload.get("items"), list)
            or not items_payload["items"]):
        raise IndexCorruptError("知识库条目文件结构无效。")
    items = items_payload["items"]
    seen_ids = set()
    for item in items:
        if not isinstance(item, dict) or any(field not in item for field in REQUIRED_ITEM_FIELDS):
            raise IndexCorruptError("知识库条目缺少必需字段。")
        try:
            validate_item(item)
        except (ValueError, KeyError, TypeError):
            raise IndexCorruptError("知识库条目字段格式无效。") from None
        if item["id"] in seen_ids:
            raise IndexCorruptError("知识库条目 ID 重复。")
        seen_ids.add(item["id"])
        snapshot = item["source"]["snapshot"]
        if snapshot not in files:
            raise SourceInvalidError(f"知识库条目 {item['id']} 的来源快照未纳入清单。")
        if item["source"]["snapshot_sha256"] != files[snapshot]:
            raise SourceInvalidError(f"知识库条目 {item['id']} 的来源摘要与快照不一致。")
        if snapshot not in source_map:
            raise SourceInvalidError(f"知识库条目 {item['id']} 的来源快照缺少清单记录。")

    index_bytes, index_manifest = _read_json(index_manifest_path, "知识库索引清单")
    index_manifest_sha256 = sha256_bytes(index_bytes)
    if not isinstance(index_manifest, dict) or index_manifest.get("schema") != INDEX_SCHEMA:
        raise IndexCorruptError("知识库索引清单结构版本无效。")
    if (index_manifest.get("kind") != "contract_knowledge_index"
            or index_manifest.get("version") != version
            or index_manifest.get("knowledge_version") != version):
        raise IndexCorruptError("知识库索引清单与知识版本不一致。")
    if index_manifest.get("knowledge_manifest_sha256") != knowledge_manifest_sha256:
        raise IndexCorruptError("知识库索引绑定的知识清单摘要不匹配，可能版本已损坏或被替换。")
    if index_manifest.get("items_sha256") != items_sha:
        raise IndexCorruptError("知识库索引与条目摘要不一致。")
    if index_manifest.get("item_count") != len(items):
        raise IndexCorruptError("知识库索引条目数量与知识版本不一致。")

    model = index_manifest.get("model")
    if not isinstance(model, dict) or not {"name", "revision", "relative_dir", "files", "pooling", "max_length"} <= set(model):
        raise IndexCorruptError("知识库索引清单缺少模型版本信息。")
    bm25_params = index_manifest.get("bm25")
    if not isinstance(bm25_params, dict) or not isinstance(bm25_params.get("k1"), (int, float)) or not isinstance(bm25_params.get("b"), (int, float)):
        raise IndexCorruptError("知识库索引清单缺少 BM25 参数。")
    rrf = index_manifest.get("rrf")
    if not isinstance(rrf, dict) or not isinstance(rrf.get("k"), int) or rrf["k"] <= 0:
        raise IndexCorruptError("知识库索引清单缺少 RRF 参数。")
    dimension = index_manifest.get("dimension")
    if not isinstance(dimension, int) or dimension <= 0:
        raise IndexCorruptError("知识库索引清单缺少有效向量维度。")

    index_files = index_manifest.get("files")
    if not isinstance(index_files, dict) or not {"bm25.json", "vectors.faiss"} <= set(index_files):
        raise IndexCorruptError("知识库索引清单缺少索引文件摘要。")
    for relative, expected in index_files.items():
        path = _within(index_dir, relative)
        if not path.is_file():
            raise IndexMissingError(f"知识库索引文件缺失：{relative}，请重新构建索引后重试。")
        if sha256_bytes(path.read_bytes()) != expected:
            raise IndexCorruptError(f"知识库索引文件摘要不匹配：{relative}")

    try:
        bm25_payload = json.loads((index_dir / "bm25.json").read_text("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise IndexCorruptError("知识库 BM25 索引文件损坏。") from None
    if (not isinstance(bm25_payload, dict) or bm25_payload.get("schema") != INDEX_SCHEMA
            or bm25_payload.get("item_ids") != [item["id"] for item in items]
            or not isinstance(bm25_payload.get("tokens"), list)
            or len(bm25_payload["tokens"]) != len(items)
            or any(not isinstance(row, list) or any(not isinstance(token, str) for token in row)
                   for row in bm25_payload["tokens"])):
        raise IndexCorruptError("知识库 BM25 索引与知识条目不对应。")

    return VerifiedVersion(
        storage=storage,
        version=version,
        knowledge_dir=knowledge_dir,
        index_dir=index_dir,
        items=tuple(items),
        tokens=tuple(tuple(row) for row in bm25_payload["tokens"]),
        knowledge_manifest=manifest,
        knowledge_manifest_sha256=knowledge_manifest_sha256,
        index_manifest=index_manifest,
        index_manifest_sha256=index_manifest_sha256,
    )


def verify_summary(verified: VerifiedVersion) -> dict:
    counts = {category: 0 for category in CATEGORIES}
    for item in verified.items:
        counts[item["category"]] += 1
    return {
        "ok": True,
        "version": verified.version,
        "items": len(verified.items),
        "counts": counts,
        "knowledge_manifest_sha256": verified.knowledge_manifest_sha256,
        "index_manifest_sha256": verified.index_manifest_sha256,
        "items_sha256": verified.knowledge_manifest["items_sha256"],
        "files": verified.index_manifest["files"] | {"items.json": verified.knowledge_manifest["items_sha256"]},
        "model": {
            "name": verified.index_manifest["model"]["name"],
            "revision": verified.index_manifest["model"]["revision"],
            "dimension": verified.index_manifest["dimension"],
        },
        "sources": len(verified.knowledge_manifest["sources"]),
    }
