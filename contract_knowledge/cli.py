"""离线构建、校验与评测 CLI。"""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

from . import DEFAULT_VERSION
from .builder import build_version
from .errors import KnowledgeError
from .evaluation import evaluate_version
from .model import BGE_CACHE_RELATIVE, BertClsEmbedder, BGE_FILE_SHA256, BGE_MAX_LENGTH, bge_manifest_info
from .store import check_version_name, verify_summary, verify_version


def repo_root_default() -> Path:
    return Path(__file__).resolve().parents[1]


def _print(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _build(args) -> int:
    storage = Path(args.storage).resolve()
    check_version_name(args.version)
    knowledge_target = storage / "knowledge" / args.version
    index_target = storage / "indexes" / args.version
    if knowledge_target.exists() or index_target.exists():
        raise FileExistsError(f"版本目录已存在，拒绝覆盖：{args.version}")
    repo_root = Path(args.repo_root or repo_root_default()).resolve()
    sources_dir = Path(args.sources) if args.sources else repo_root / "knowledge_sources"
    model_dir = Path(args.model_dir) if args.model_dir else storage / BGE_CACHE_RELATIVE
    model_dir = model_dir.resolve()
    model_info = bge_manifest_info(storage, model_dir, batch_size=args.batch_size, device=args.device)
    embedder = BertClsEmbedder(
        model_dir, BGE_FILE_SHA256, max_length=BGE_MAX_LENGTH,
        batch_size=args.batch_size, device=args.device,
    )
    summary = build_version(
        storage, args.version, sources_dir=sources_dir, repo_root=repo_root,
        embedder=embedder, model_info=model_info, device=args.device,
        batch_size=args.batch_size,
    )
    _print(summary)
    return 0


def _verify(args) -> int:
    verified = verify_version(Path(args.storage).resolve(), args.version)
    _print(verify_summary(verified))
    return 0


def _evaluate(args) -> int:
    repo_root = Path(args.repo_root or repo_root_default()).resolve()
    queries = Path(args.queries) if args.queries else repo_root / "knowledge_eval" / "queries.json"
    output = Path(args.output) if args.output else None
    report = evaluate_version(
        Path(args.storage).resolve(), args.version, queries,
        output_path=output,
    )
    _print({
        "version": report["version"],
        "queries": len(report["per_query"]),
        "queries_file_sha256": report["queries_file_sha256"],
        "results": report["results"],
        "timing_ms": report["timing_ms"],
        "output": report["output"],
    })
    return 0


def main(argv=None) -> int:
    parser = ArgumentParser(prog="python -m contract_knowledge", description="契衡法律知识库构建、校验与评测")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="从固定来源快照构建知识库版本与混合检索索引")
    build.add_argument("--version", default=DEFAULT_VERSION)
    build.add_argument("--storage", required=True, type=Path, help="持久化存储根目录")
    build.add_argument("--model-dir", type=Path, help="固定的本地 BGE 模型目录（默认 storage/cache/bge-small-zh-v1.5/<revision>）")
    build.add_argument("--sources", type=Path, help="仓库知识来源快照目录（默认 knowledge_sources）")
    build.add_argument("--repo-root", type=Path)
    build.add_argument("--device", default="cpu")
    build.add_argument("--batch-size", type=int, default=16)
    build.set_defaults(handler=_build)

    verify = sub.add_parser("verify", help="校验知识库清单、来源快照与索引文件摘要")
    verify.add_argument("--version", default=DEFAULT_VERSION)
    verify.add_argument("--storage", required=True, type=Path)
    verify.set_defaults(handler=_verify)

    evaluate = sub.add_parser("evaluate", help="在固定查询集上评测 BM25、BGE 与 RRF 混合检索")
    evaluate.add_argument("--version", default=DEFAULT_VERSION)
    evaluate.add_argument("--storage", required=True, type=Path)
    evaluate.add_argument("--queries", type=Path, help="固定查询集 JSON（默认 knowledge_eval/queries.json）")
    evaluate.add_argument("--output", type=Path, help="报告路径（默认 storage/knowledge/<版本>/evaluation.json）")
    evaluate.add_argument("--repo-root", type=Path)
    evaluate.set_defaults(handler=_evaluate)

    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except FileExistsError as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1
    except KnowledgeError as error:
        print(f"错误 [{error.code}]：{error.message}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1
