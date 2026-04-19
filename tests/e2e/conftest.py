"""
端到端测试 fixtures — AI 网关

使用 subprocess 管理 Docker Compose 环境（无需 pytest-docker 插件）。

运行方式：
    # 启动完整 E2E 测试（需要 Docker 环境）
    GATEWAY_E2E_ENABLED=1 pytest -m e2e tests/e2e/ -v

    # 仅运行 E2E 测试（跳过其他测试）
    GATEWAY_E2E_ENABLED=1 pytest -m e2e -v

前置条件：
    - Docker 和 Docker Compose 已安装并运行
    - 项目根目录存在 docker-compose.yml
    - 可选：设置 LITELLM_MASTER_KEY、OPENAI_API_KEY_1 等环境变量

注意：
    - 所有 E2E 测试均标记为 @pytest.mark.e2e
    - 当 GATEWAY_E2E_ENABLED 未设置时，所有 E2E 测试自动跳过
    - Docker Compose 环境在 session 级别启动/停止，避免重复启动
"""

import os
import subprocess
import time
import pytest
import httpx


# ---------------------------------------------------------------------------
# pytest markers 配置
# ---------------------------------------------------------------------------

def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "e2e: 端到端测试，需要 Docker Compose 环境（通过 GATEWAY_E2E_ENABLED=1 启用）",
    )


# ---------------------------------------------------------------------------
# Docker Compose 管理
# ---------------------------------------------------------------------------

def _project_root() -> str:
    """返回项目根目录（docker-compose.yml 所在目录）。"""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _compose_up(project_root: str) -> None:
    """启动 Docker Compose 服务并等待健康检查通过。"""
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait"],
        cwd=project_root,
        check=True,
        capture_output=True,
        text=True,
    )


def _compose_down(project_root: str) -> None:
    """停止并清理 Docker Compose 服务。"""
    subprocess.run(
        ["docker", "compose", "down", "--remove-orphans"],
        cwd=project_root,
        check=False,
        capture_output=True,
        text=True,
    )


def _wait_for_gateway(url: str, timeout: int = 120) -> None:
    """轮询网关健康检查端点，直到服务就绪或超时。"""
    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        try:
            resp = httpx.get(f"{url}/health", timeout=5)
            if resp.status_code == 200:
                return
        except Exception as exc:
            last_error = exc
        time.sleep(3)
    raise TimeoutError(
        f"网关在 {timeout}s 内未就绪，最后错误：{last_error}"
    )


# ---------------------------------------------------------------------------
# Session 级 Docker Compose fixture
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def docker_compose_env():
    """
    Session 级 fixture：启动 Docker Compose 环境，测试结束后自动停止。

    仅在 GATEWAY_E2E_ENABLED 环境变量设置时执行，否则跳过。
    """
    if not os.environ.get("GATEWAY_E2E_ENABLED"):
        pytest.skip("GATEWAY_E2E_ENABLED 未设置，跳过 E2E 测试")

    root = _project_root()
    _compose_up(root)
    try:
        yield root
    finally:
        _compose_down(root)


# ---------------------------------------------------------------------------
# 基础 fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def gateway_url(docker_compose_env) -> str:
    """返回网关 URL，默认 http://localhost:4000。"""
    url = os.environ.get("GATEWAY_URL", "http://localhost:4000")
    _wait_for_gateway(url)
    return url


@pytest.fixture(scope="session")
def master_key() -> str:
    """从环境变量读取 Master Key，默认 sk-test-master-key。"""
    return os.environ.get("LITELLM_MASTER_KEY", "sk-test-master-key")


@pytest.fixture
async def e2e_client(gateway_url: str, master_key: str):
    """
    返回 httpx.AsyncClient，base_url 为 gateway_url，
    默认携带 Master Key 认证 Header。
    """
    headers = {"Authorization": f"Bearer {master_key}"}
    async with httpx.AsyncClient(
        base_url=gateway_url,
        headers=headers,
        timeout=30.0,
    ) as client:
        yield client
