#!/usr/bin/env python3
"""改模与拧/拨交错·半截脚本（两方向）。

缓变→步进、步进→缓变各跑一遍：
  - 在改模事务中途暂停（故障钩子），并发打旧轨与「一次拨到目标」入口；
  - 断言：旧轨请求被挡下（锁后读到新 mode 而拒），新轨口径唯一，最终账自洽；
  - 作废臂再跑一遍，断言并发后单仍是终结、旧剩余不可续。

跑法：/tmp/tsvenv/bin/python /workspace/scripts/interleave_mode_rebase.py
"""
from __future__ import annotations
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mode_change_checks as H  # noqa: E402

PAUSE_ENV = {"TIMESLEW_TEST_HOOKS": "1", "TIMESLEW_PAUSE_MODE_CHANGE": "after_ticket_update",
             "TIMESLEW_PAUSE_SECONDS": "0.8"}


def _start(base, mode, twists=3):
    H.free_device(base)
    H.call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    H.ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": mode})
    tid = H.call(base, "GET", "/校时单")[1][0]["id"]
    # 步进单一次就拨到目标，没法「拨一半」；只有缓变单能拧到半截。
    if mode == "缓变":
        for _ in range(twists):
            H.ok(base, f"/拧表/{tid}", {"apply_ms": 500})
    return tid


def _run_direction(base, old_mode, policy, concurrent_path, concurrent_body, expect_concurrent):
    tid = _start(base, old_mode)
    result = {}

    def changer():
        result["ticket"] = H.ok(base, f"/校时单/{tid}/改模", {"policy": policy})

    th = threading.Thread(target=changer)
    th.start()
    time.sleep(0.25)  # 落在暂停窗内
    t0 = time.time()
    code, payload = H.call(base, "POST", concurrent_path.format(tid=tid), concurrent_body, expect_error=True)
    elapsed = time.time() - t0
    th.join()
    final = H.call(base, "GET", f"/校时单/{tid}/进度")[1]
    return tid, code, payload, elapsed, final, result["ticket"]


def case_keep_slew_to_step(base):
    print("\n[交错 A] 缓变→步进 / 保留进度：并发打旧拧轨")
    tid, code, payload, elapsed, final, changed = _run_direction(
        base, "缓变", "保留进度", "/拧表/{tid}", {"apply_ms": 200}, expect_concurrent=409)
    H.check(code == 409, "旧拧轨并发请求被拒（改模提交后读到步进）", (code, payload))
    H.check(elapsed >= 0.5, "请求确实撞上了改模暂停窗（被写锁挡住）", f"{elapsed:.2f}s")
    H.check(final["mode"] == "步进" and H.is_on_track(final, "步进"), "现役轨=步进")
    H.check(final["remaining_ms"] == 1500, "只剩改模前 3 次拧的进度（3000-1500=1500），没被并发的旧拧重复记账",
            final["remaining_ms"])
    H.check(final["local_ms"] == final["target_ms"] - final["remaining_ms"], "local=目标-剩余 自洽")
    H.check(changed["audit"]["remaining_before_ms"] == 1500 == changed["audit"]["remaining_after_ms"],
            "审计 recorded 前后剩余一致")


def case_keep_step_to_slew(base):
    print("\n[交错 B] 步进→缓变 / 保留进度：并发打旧拨轨")
    tid, code, payload, elapsed, final, changed = _run_direction(
        base, "步进", "保留进度", "/拨表/{tid}", None, expect_concurrent=409)
    H.check(code == 409, "旧拨轨并发请求被拒", (code, payload))
    H.check(final["mode"] == "缓变" and H.is_on_track(final, "缓变"), "现役轨=缓变")
    H.check(final["remaining_ms"] == 3000, "步进单未拨，剩余=满 3000 原样保留", final["remaining_ms"])
    H.check(final["local_ms"] == final["target_ms"] - final["remaining_ms"], "三元自洽")
    H.check(changed["audit"]["active_track_after"] == "缓变", "审计现役轨=缓变")


def case_void_interleaved(base):
    print("\n[交错 C] 作废口径：并发后仍终结、旧剩余不可续")
    tid = _start(base, "缓变")
    result = {}

    def changer():
        result["ticket"] = H.ok(base, f"/校时单/{tid}/改模", {"policy": "作废进度"})

    th = threading.Thread(target=changer)
    th.start()
    time.sleep(0.25)
    code, payload = H.call(base, "POST", f"/拧表/{tid}", {"apply_ms": 200}, expect_error=True)
    th.join()
    final = H.call(base, "GET", f"/校时单/{tid}/进度")[1]
    H.check(code in (409, 500), "并发旧拧被挡", (code, payload))
    H.check(final["status"] != "在途" and final["remaining_ms"] is None, "最终单终结、剩余清空",
            (final["status"], final["remaining_ms"]))
    H.check(not H.can_slew(base, tid) and not H.can_step(base, tid), "两轨入口皆不可用")


def main():
    proc, base, dbdir = H.fresh_case(PAUSE_ENV)
    try:
        case_keep_slew_to_step(base)
        case_keep_step_to_slew(base)
        case_void_interleaved(base)
    finally:
        H.teardown(proc, dbdir)
    print("\n交错脚本全部通过。")


if __name__ == "__main__":
    main()
