from contextlib import contextmanager
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, event


def connect(database: Path):
    engine = create_engine(
        URL.create("sqlite", database=str(database.resolve())),
        hide_parameters=True,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


@contextmanager
def own_worker(database: Path):
    database = database.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    # 保留锁文件路径，避免删除后并发启动者锁住不同文件。关闭句柄即释放锁。
    with database.with_suffix(database.suffix + ".worker.lock").open("a+b") as lock:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("此存储已被本机审查服务占用，请关闭该服务后重试。") from error
        yield


def migrate(database: Path) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    engine = connect(database)
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        from backend.review_risks import backfill_snapshots

        backfill_snapshots(engine)
    finally:
        engine.dispose()
