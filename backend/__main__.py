from argparse import ArgumentParser
from pathlib import Path

import uvicorn

from backend.app import create_app


def main() -> None:
    parser = ArgumentParser(description="启动契衡本机工作台。")
    parser.add_argument("--storage-root", type=Path, required=True, help="持久化根目录的绝对路径")
    parser.add_argument("--artifact-root", type=Path, help="独立的已验收模型产物目录")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--api-only", action="store_true", help="前端由 Vite 开发服务提供")
    args = parser.parse_args()
    if not args.storage_root.is_absolute():
        parser.error("--storage-root 必须是绝对路径")
    if args.artifact_root is not None and not args.artifact_root.is_absolute():
        parser.error("--artifact-root 必须是绝对路径")
    web_root = None if args.api_only else Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if web_root and not (web_root / "index.html").is_file():
        parser.error("请先在 frontend 目录运行 pnpm build，或使用 --api-only")
    database = args.storage_root / "runtime" / "contracts.sqlite3"
    uvicorn.run(
        create_app(
            database, web_root, migrate_schema=True, artifact_root=args.artifact_root or args.storage_root,
            storage_root=args.storage_root,
        ),
        host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False,
        timeout_graceful_shutdown=2,
    )


if __name__ == "__main__":
    main()
