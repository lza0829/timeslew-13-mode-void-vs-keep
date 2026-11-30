"""测试用故障注入点。

默认完全关闭；只有显式设置 TIMESLEW_TEST_HOOKS=1 且
TIMESLEW_FAULT_MODE_CHANGE=<点名> 时才会在建模流程中途抛错，
用来验证「做到一半失败必须回到改模前」。
生产环境不设这两个变量即无任何影响。
"""
from __future__ import annotations
import os
import time


def _enabled() -> bool:
    return os.environ.get("TIMESLEW_TEST_HOOKS") == "1"


def maybe_fault(point: str) -> None:
    if not _enabled():
        return
    target = os.environ.get("TIMESLEW_FAULT_MODE_CHANGE")
    if target and target == point:
        raise RuntimeError(f"注入故障：改模在「{point}」之后中断")


def maybe_pause(point: str) -> None:
    """把改模事务停在某个点，给并发请求开一个「半截」窗口。

    只有 TIMESLEW_TEST_HOOKS=1 且 TIMESLEW_PAUSE_MODE_CHANGE=<点名> 时才生效。
    """
    if not _enabled():
        return
    target = os.environ.get("TIMESLEW_PAUSE_MODE_CHANGE")
    if target and target == point:
        time.sleep(float(os.environ.get("TIMESLEW_PAUSE_SECONDS", "0.6")))
