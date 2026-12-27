"""测试套件注册表：四类内置套件 + 可选的真实系统只读套件，页面、CLI 与调度器共用。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SuiteDef:
    key: str
    name: str
    category: str
    tagline: str
    description: str
    bullets: tuple[str, ...]
    path: str
    requires_sut: bool
    accent: str
    icon: str
    external: bool = False


SUITES: dict[str, SuiteDef] = {
    "unit": SuiteDef(
        key="unit",
        name="单元测试",
        category="unit",
        tagline="函数与业务规则层验证",
        description=(
            "使用 pytest 直接测试任务模型的字段校验、状态流转规则与异常边界，"
            "不依赖数据库、网络或浏览器。执行最快，是每次提交后回归的第一道防线。"
        ),
        bullets=(
            "标题、描述的裁剪与长度边界",
            "优先级、状态、标签、截止日期的枚举与格式校验",
            "纯逻辑测试，无外部依赖，毫秒级反馈",
        ),
        path="suites/unit",
        requires_sut=False,
        accent="#7c8ff5",
        icon="unit",
    ),
    "api": SuiteDef(
        key="api",
        name="接口测试",
        category="api",
        tagline="HTTP 契约与业务链路验证",
        description=(
            "通过 httpx 对 FastAPI 提供的 REST 接口做端到端验证：覆盖正常流程、参数校验、"
            "资源不存在与删除后的数据一致性；写入类用例自动创建独立测试数据并在结束后清理。"
        ),
        bullets=(
            "创建、查询、更新、删除的完整主流程",
            "422 参数校验与 404 资源不存在等异常路径",
            "按状态 / 优先级筛选、关键字搜索与统计一致性",
        ),
        path="suites/api",
        requires_sut=True,
        accent="#35c6a0",
        icon="api",
    ),
    "ui": SuiteDef(
        key="ui",
        name="UI 自动化测试",
        category="ui",
        tagline="真实浏览器走查用户旅程",
        description=(
            "使用 Playwright 驱动无头浏览器，按真实用户路径操作 TaskFlow 页面："
            "新增、搜索、切换状态、删除任务与异常提示，并自动归档关键截图与页面健康检查。"
        ),
        bullets=(
            "页面加载、无横向溢出、无控制台错误",
            "新建 / 完成 / 搜索 / 删除的完整用户旅程",
            "关键页面截图与失败现场自动留档",
        ),
        path="suites/ui",
        requires_sut=True,
        accent="#ffb454",
        icon="ui",
    ),
    "perf": SuiteDef(
        key="perf",
        name="性能测试",
        category="perf",
        tagline="并发压测与 SLA 阈值判定",
        description=(
            "内置异步压测引擎读取 YAML 场景，按指定并发与持续时间对读、写接口施压，"
            "统计吞吐量、延迟分位与错误率，并将 SLA 阈值判定为可追溯的通过 / 失败检查项。"
        ),
        bullets=(
            "场景、负载与 SLA 阈值全部由 YAML 定义",
            "RPS、P50、P95、P99、最大延迟与错误率分秒采样",
            "写入接口带唯一后缀，也可通过 TESTFLOW_BASE_URL 指向测试环境",
        ),
        path="suites/performance/scenarios.yaml",
        requires_sut=True,
        accent="#c887ff",
        icon="perf",
    ),
    "erp": SuiteDef(
        key="erp",
        name="ERP 只读测试",
        category="erp",
        tagline="真实业务系统 · 登录与用户管理只读巡检",
        description=(
            "面向真实部署的 ERP（资源协同）管理平台：使用测试账号登录取得令牌，验证身份与权限、"
            "菜单路由、角色、用户分页 / 搜索、部门树，并用真实浏览器走查登录页与用户管理页。"
            "全部用例严格只读，不新增、修改、删除任何业务数据，也不对此共享环境施压。"
        ),
        bullets=(
            "登录、令牌拒绝与管理员身份 / 权限确认",
            "用户列表分页与搜索、角色与菜单数据契约",
            "真实浏览器登录、侧栏菜单巡检与只读查询交互",
            "凭据仅从环境变量读取，不写入仓库、报告或截图",
        ),
        path="suites/erp",
        requires_sut=False,
        accent="#4f9cf9",
        icon="erp",
        external=True,
    ),
}

SUITE_KEYS: tuple[str, ...] = ("unit", "api", "ui", "perf")

assert set(SUITE_KEYS) < set(SUITES)
assert {key for key, suite in SUITES.items() if suite.external} == {"erp"}
