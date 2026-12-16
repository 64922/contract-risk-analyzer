"""使用已构建的桌面端和真实本机服务验证 TXT 导入。"""

from argparse import ArgumentParser
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import mkdtemp
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


BODY = "测试合同\n甲方：测试采购方\n乙方：测试供货方\n第一条 设备交付后十日内验收。"
ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def service(storage: Path, artifact_root: Path | None = None, env: dict[str, str] | None = None):
    with socket.socket() as resource:
        resource.bind(("127.0.0.1", 0))
        port = resource.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    command = [sys.executable, "-m", "backend", "--storage-root", str(storage), "--port", str(port)]
    if artifact_root is not None:
        command += ["--artifact-root", str(artifact_root)]
    environment = os.environ | {"PYTHONUTF8": "1"}
    if env:
        environment.update(env)
    with (storage / f"server-{port}.log").open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=environment,
        )
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError(f"本机服务启动失败，详见 {log.name}")
                try:
                    with urlopen(url, timeout=0.2):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"本机服务未就绪，详见 {log.name}")
            yield url
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def run(storage: Path):
    filename = "测试合同.txt"
    (storage / filename).write_text(BODY, encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        with service(storage) as url:
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/reviews", lambda route: route.fulfill(json={"total": "错误", "recent": []}), times=1)
            page.goto(url)
            expect(page.get_by_role("alert")).to_contain_text("合同信息格式错误")
            page.get_by_role("button", name="重试", exact=True).click()
            expect(page.get_by_text("暂无本机审查记录")).to_be_visible()
            for name, content in (("无效.exe", b"x"), (filename, b""), (filename, b"%PDF-1.7")):
                page.locator('input[type="file"]').set_input_files({
                    "name": name, "mimeType": "application/octet-stream", "buffer": content,
                })
                expect(page.get_by_role("dialog").get_by_text("无法选择合同")).to_be_visible()
                page.get_by_role("button", name="返回工作台").click()
            page.locator('input[type="file"]').set_input_files(storage / filename)
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            cloud = page.get_by_role("checkbox", name="云端增强分析")
            expect(cloud).to_be_enabled()
            expect(cloud).not_to_be_checked()
            expect(page.get_by_text("云端分析尚未接入")).to_have_count(0)
            expect(page.get_by_text("仅执行本地规则检查，跳过语义审查、依据检索与依据核验。")).to_be_visible()
            expect(page.get_by_text("第一条 设备交付后十日内验收。")).to_be_visible()
            page.get_by_label("合同类型").select_option("service")
            page.get_by_label("甲方", exact=True).fill("确认后的主体")
            expect(page.get_by_text("第一条 设备交付后十日内验收。")).to_be_visible()
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"txt-confirm-{width}.png")
            with page.expect_response("**/workflow/events") as progress:
                page.get_by_role("button", name="确认并保存").click()
            assert progress.value.headers["content-type"].startswith("text/event-stream")
            # 等待文档和结果两个各最多 20 秒的本机节点，以及事件传输。
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=45_000)
            scan_url = page.url
            assert "#scan/" in scan_url
            # 快照接口不可用时，仍可通过真实 SSE 重放恢复节点进度。
            page.route("**/workflow", lambda route: route.fulfill(status=503), times=1)
            page.route("**/api/reviews/*", lambda route: route.fulfill(status=503), times=1)
            page.reload()
            expect(page.get_by_role("button", name="重试读取合同")).to_be_visible()
            expect(page.get_by_text("本地模式", exact=False)).to_have_count(0)
            page.get_by_role("button", name="重试读取合同").click()
            expect(page.get_by_text("本地模式", exact=False)).to_be_visible()
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible()
            assert page.url == scan_url
            page.locator("summary").filter(has_text="文档解析").click()
            expect(page.get_by_text("已校验", exact=False)).to_be_visible()
            assert "ms" in page.locator("summary").filter(has_text="文档解析").inner_text()
            page.locator("summary").filter(has_text="风险规则").click()
            expect(page.get_by_text("已执行", exact=False)).to_be_visible()
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                expect(page.get_by_role("button", name="查看本地结果")).to_be_visible()
                page.wait_for_function("""() => {
                    const graph = document.querySelector('.graph').getBoundingClientRect()
                    const nodes = [...document.querySelectorAll('.graph .react-flow__node')]
                    return nodes.length === 8 && nodes.every(node => {
                        const box = node.getBoundingClientRect()
                        return box.left >= graph.left - 1 && box.right <= graph.right + 1
                            && box.top >= graph.top - 1 && box.bottom <= graph.bottom + 1
                    })
                }""")
                page.screenshot(path=storage / f"workflow-{width}.png", full_page=True)
            page.get_by_role("button", name="查看本地结果").click()
            expect(page.get_by_text("第一条 设备交付后十日内验收。", exact=True)).to_be_visible()
            expect(page.locator(".scorebox summary")).to_contain_text("综合风险指数")
            page.get_by_role("button", name="导出报告", exact=True).click()
            summary = page.locator(".a4:visible")
            expect(summary).to_contain_text("本地规则部分覆盖")
            expect(summary).to_contain_text("本地模型不可用")
            expect(page.get_by_role("button", name="打印 / 另存为 PDF")).to_be_enabled()
            page.get_by_role("button", name="返回审查", exact=True).click()
            page.get_by_role("button", name="要素透视").click()
            expect(page.get_by_text("本地模型不可用，请检查已验收的模型文件后重新审查。")).to_be_visible()
            page.reload()
            expect(page.get_by_text("第一条 设备交付后十日内验收。", exact=True)).to_be_visible()
            assert not errors, errors
            page.close()
        with service(storage) as url:
            page = browser.new_page()
            page.goto(url)
            page.get_by_role("button", name=f"{filename} TXT 已保存").click()
            expect(page.get_by_text("第一条 设备交付后十日内验收。")).to_be_visible()
            expect(page.get_by_label("甲方", exact=True)).to_have_value("确认后的主体")
            expect(page.get_by_role("checkbox", name="云端增强分析")).to_be_disabled()
            expect(page.get_by_role("checkbox", name="云端增强分析")).not_to_be_checked()

            page.get_by_role("button", name="查看审查进度").click()
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible()
            page.get_by_role("button", name="返回工作台").click()
            page.locator('input[type="file"]').set_input_files({
                "name": "延迟保存测试.txt", "mimeType": "application/octet-stream", "buffer": BODY.encode(),
            })
            pending = []
            page.route("**/confirmation", pending.append)
            with page.expect_request("**/confirmation"):
                page.get_by_role("button", name="确认并保存").click()
            page.locator("nav").get_by_role("button", name="工作台").click()
            # 首页示例走真实上传链，核对仿真标记与真实确认页。
            with page.expect_response("**/api/documents") as uploaded:
                page.get_by_role("button", name="买卖合同", exact=True).click()
            assert uploaded.value.ok
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            expect(page.locator(".setup .paper")).to_contain_text("仿真示例")
            expect(page.get_by_label("合同类型")).to_have_value("sale")
            expect(page.get_by_label("甲方", exact=True)).to_have_value("云舟科技有限公司")
            expect(page.get_by_role("button", name="确认并保存")).to_be_visible()

            with page.expect_response("**/confirmation") as completed:
                pending[0].continue_()
            assert completed.value.ok
            completed.value.finished()
            page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            # 过期确认响应不得离开当前仿真示例确认页。
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            expect(page.locator(".setup .paper")).to_contain_text("仿真示例")
            expect(page.get_by_role("button", name="确认并保存")).to_be_visible()
        browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute():
        parser.error("--test-root 必须是隔离测试目录的绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="desktop-", dir=args.test_root))
    run(storage)
    print(f"TXT 桌面导入、列表重试、保存、重启读取与延迟响应回归通过，产物目录：{storage}")
