"""构建、冻结与复核中文合同离线语料。"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import official, synthetic
from .annotation import CLAUSE_LABELS, ENTITY_LABELS, KINDS, SPLITS, validate_documents
from .quality import report

SCHEMA_VERSION = "1"
ARTIFACTS = ("documents.jsonl", "splits.json", "quality.json")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def partition(seed, with_sources):
    groups = {}
    for kind in KINDS:
        families = sorted(
            (name for name, (category, _, _) in synthetic.TEMPLATES.items() if category == kind),
            key=lambda name: digest(f"{seed}:{name}".encode("utf-8")),
        )
        for family, split in zip(families, SPLITS, strict=True):
            groups[family] = {
                "family": family, "split": split, "kind": kind, "method": "synthetic",
                "publisher": "契衡项目", "version": SCHEMA_VERSION, "usage": "项目生成的虚构合同仿真数据",
                "annotation_source": "模板条款类别和插值字段",
            }
    if with_sources:
        for source, meta in official.SOURCES.items():
            groups[source] = {
                **meta, "family": source, "split": "train", "method": "official",
                "usage": official.USAGE, "usage_url": official.USAGE_URL,
                "annotation_source": "指定公开条款段及实体表达式",
                "text_sha256": official.TEXT_SHA256[source],
                "file": f"sources/{meta['file']}",
            }
    return groups


def check_split(groups, documents):
    families = {}
    for group in groups.values():
        family, split, kind = (group[field] for field in ("family", "split", "kind"))
        if split not in SPLITS or kind not in KINDS or families.setdefault(family, split) != split:
            raise ValueError("合同类型无效或同一模板家族跨集")
    validate_documents(documents, groups)
    if {(doc["kind"], doc["split"]) for doc in documents} != {
        (kind, split) for kind in KINDS for split in SPLITS
    }:
        raise ValueError("每个划分都应覆盖三类合同")


def verify(path):
    manifest = json.loads((path / "manifest.json").read_bytes())
    groups = json.loads((path / "splits.json").read_bytes())
    variants = manifest["variants_per_synthetic_family"]
    if (
        manifest["offset_unit"] != "unicode_codepoint"
        or manifest["entity_labels"] != list(ENTITY_LABELS)
        or manifest["clause_labels"] != list(CLAUSE_LABELS)
        or type(variants) is not int or variants < 1
        or type(manifest["seed"]) is not int
        or type(manifest["official_sources"]) is not bool
    ):
        raise ValueError("语料清单的标签、偏移单位或构建参数无效")
    expected = partition(manifest["seed"], manifest["official_sources"])
    if manifest["schema_version"] != SCHEMA_VERSION or groups != expected:
        raise ValueError("版本或来源/家族划分与冻结清单不一致")
    snapshots = [group["file"] for group in groups.values() if group["method"] == "official"]
    if set(manifest["files"]) != set(ARTIFACTS) | set(snapshots):
        raise ValueError("缺少冻结清单所需文件")
    for name, sha256 in manifest["files"].items():
        if digest((path / name).read_bytes()) != sha256:
            raise ValueError(f"文件哈希不匹配：{name}")
    docs = [
        json.loads(line)
        for line in (path / "documents.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    check_split(groups, docs)
    counts = Counter(doc["source"] for doc in docs)
    if any(counts[source] != variants for source, group in groups.items() if group["method"] == "synthetic"):
        raise ValueError("语料清单的家族变体数与实际样本不一致")
    for source, group in groups.items():
        if group["method"] == "official":
            source_docs = [doc for doc in docs if doc["source"] == source]
            expected_doc = official.document(source, group, (path / group["file"]).read_bytes())
            if source_docs != [expected_doc]:
                raise ValueError(f"公开正文与冻结快照的映射不一致：{source}")
    if report(docs, groups) != json.loads((path / "quality.json").read_bytes()):
        raise ValueError("质量报告与实际样本不一致")
    return len(docs)


def build(output, version, seed, variants, sources):
    if output.exists():
        raise ValueError(f"产物目录已存在：{output}")
    groups = partition(seed, sources is not None)
    documents = []
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        path = Path(temporary) / "dataset"
        path.mkdir()
        snapshots = []
        for source, group in groups.items():
            if group["method"] == "official":
                name = group["file"]
                raw = (sources / Path(name).name).read_bytes()
                documents.append(official.document(source, group, raw))
                (path / name).parent.mkdir(exist_ok=True)
                (path / name).write_bytes(raw)
                snapshots.append(name)
            else:
                documents.extend(synthetic.documents(source, group, seed, variants))
        check_split(groups, documents)
        (path / "documents.jsonl").write_bytes("".join(
            json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            for doc in documents
        ).encode("utf-8"))
        (path / "splits.json").write_bytes(json_bytes(groups))
        (path / "quality.json").write_bytes(json_bytes(report(documents, groups)))
        manifest = {
            "schema_version": SCHEMA_VERSION, "dataset_version": version,
            "seed": seed, "variants_per_synthetic_family": variants,
            "official_sources": sources is not None, "offset_unit": "unicode_codepoint",
            "entity_labels": ENTITY_LABELS, "clause_labels": CLAUSE_LABELS,
            "files": {name: digest((path / name).read_bytes()) for name in (*ARTIFACTS, *snapshots)},
        }
        (path / "manifest.json").write_bytes(json_bytes(manifest))
        total = verify(path)
        path.rename(output)
    return total


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build", help="离线构建版本")
    builder.add_argument("--output", type=Path, required=True)
    builder.add_argument("--version", default="zh-contracts-v2")
    builder.add_argument("--seed", type=int, default=20261214)
    builder.add_argument("--variants", type=int, default=24)
    source_mode = builder.add_mutually_exclusive_group(required=True)
    source_mode.add_argument("--sources", type=Path, help="含 sales.html、service.html、lease.html 的快照目录")
    source_mode.add_argument("--synthetic-only", action="store_true", help="仅生成仿真样本")
    verifier = commands.add_parser("verify", help="重载并验证版本")
    verifier.add_argument("dataset", type=Path)
    args = parser.parse_args()
    if args.command == "build" and args.variants < 1:
        parser.error("--variants 必须大于 0")
    try:
        total = (
            build(args.output, args.version, args.seed, args.variants, args.sources)
            if args.command == "build" else verify(args.dataset)
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"语料校验失败：{error}\n")
    print(f"已校验 {total} 份合同。")


if __name__ == "__main__":
    main()
