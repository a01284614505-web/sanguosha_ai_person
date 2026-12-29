"""统一构造 httpx 客户端：尊重系统代理，代理环境畸形时降级直连。

httpx 在构造客户端时就会解析 HTTP_PROXY / NO_PROXY 等环境变量。某些
部署环境（例如 NO_PROXY 里有带方括号的 IPv6 条目 ``[::1]``，
这是 curl 等工具的合法写法，但 httpx 解析不了）会让
解析直接抛 ``httpx.InvalidURL``；它不属于 ``httpx.HTTPError``，模型
调用的 fallback 边界接不住，整次调用当场崩溃。环境里配了 SOCKS 代理
但没装 socksio 时，构造同样会以 ImportError 崩掉。

这里先按默认（trust_env=True）构造：代理配置正常时行为与原来完全
一致，靠代理访问网关的用户不受影响。构造失败才记录警告并以
trust_env=False 重试，降级为直连——畸形代理本来也用不了，直连失败
至少会走既有的 fallback 边界，而不是崩在构造阶段。
"""

import logging

import httpx

logger = logging.getLogger(__name__)


def _construct(factory, kwargs):
    if "trust_env" in kwargs:
        return factory(**kwargs)
    try:
        return factory(**kwargs)
    except (httpx.InvalidURL, ImportError) as exc:
        # 只记异常类型，不回显代理地址，避免把带凭据的代理 URL 写进日志。
        logger.warning(
            "代理环境变量无法使用（%s），本次请求降级为直连；"
            "请检查 HTTP_PROXY / NO_PROXY 设置",
            type(exc).__name__,
        )
        return factory(trust_env=False, **kwargs)


def make_client(**kwargs) -> httpx.Client:
    return _construct(httpx.Client, kwargs)


def make_async_client(**kwargs) -> httpx.AsyncClient:
    return _construct(httpx.AsyncClient, kwargs)


__all__ = ["make_client", "make_async_client"]
