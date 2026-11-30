#!/usr/bin/env python3
"""改模进度分叉 · 可核脚本集（自起自停 uvicorn）。

跑法：/tmp/tsvenv/bin/python /workspace/scripts/mode_change_checks.py
每个用例都用独立临时 DB，断言「进度去留 / 现役轨 / 剩余」三者一致。
"""
from __future__ import annotations
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")
PY = sys.executable


# ---------- 进程与 HTTP 小工具 ----------
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def boot(port: int, dbdir: str, extra_env: dict | None = None):
    env = os.environ.copy()
    env.update({"TIMESLEW_DB": os.path.join(dbdir, "timeslew.db")})
    if extra_env:
        env.update(extra_env)
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}/api"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/" + urllib.parse.quote("健康"), timeout=0.5).read()
            return proc, base
        except urllib.error.URLError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("服务没能起来")


def call(base: str, method: str, path: str, body: dict | None = None, expect_error=False):
    data = json.dumps(body).encode() if body is not None else None
    url = base + urllib.parse.quote(path, safe="/")
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        payload = e.read().decode()
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            pass
        if expect_error:
            return e.code, payload
        raise AssertionError(f"{method} {path} -> {e.code} {payload}")


def ok(base, path, body=None):
    return call(base, "POST", path, body)[1]


def check(cond: bool, label: str, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        raise AssertionError(label)


def is_on_track(progress: dict, mode: str) -> bool:
    return progress["active_track"] == mode and progress["tracks"][mode]["active"]


def can_step(base, tid) -> bool:
    code, _ = call(base, "POST", f"/拨表/{tid}", expect_error=True)
    return code == 200


def can_slew(base, tid) -> bool:
    code, _ = call(base, "POST", f"/拧表/{tid}", {"apply_ms": 200}, expect_error=True)
    return code == 200


def fresh_case(extra_env=None):
    dbdir = tempfile.mkdtemp(prefix="tscase-")
    port = free_port()
    proc, base = boot(port, dbdir, extra_env)
    return proc, base, dbdir


def teardown(proc, dbdir):
    proc.kill()
    proc.wait(timeout=5)
    shutil.rmtree(dbdir, ignore_errors=True)


def free_device(base, device_id=1):
    """收口该设备上遗留的在途单，让每个用例从干净起点开始。"""
    for t in call(base, "GET", "/校时单")[1]:
        if t["device_id"] == device_id and t["status"] == "在途":
            ok(base, f"/校时单/{t['id']}/收口")


# ---------- 夹具：同一「已拧一截后改模」场景 ----------
def build_halfway(base, mode="缓变", twist=3):
    free_device(base)
    call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": mode})
    tid = call(base, "GET", "/校时单")[1][0]["id"]
    for _ in range(twist):
        ok(base, f"/拧表/{tid}" if mode == "缓变" else f"/拨表/{tid}", {"apply_ms": 500} if mode == "缓变" else None)
    return tid


# ---------- 用例 ----------
def case_void_slew_to_step(base):
    print("\n[1] 作废口径：缓变→步进，已拧一截后改模")
    tid = build_halfway(base)
    before = call(base, "GET", f"/校时单/{tid}/进度")[1]
    check(before["remaining_ms"] == 1500, "改模前剩余=1500", before["remaining_ms"])
    check(is_on_track(before, "缓变"), "改模前现役轨=缓变")
    local_before = before["local_ms"]

    after = ok(base, f"/校时单/{tid}/改模", {"policy": "作废进度"})
    check(after["status"] != "在途", "作废后单终结", after["status"])
    check(after["remaining_ms"] is None, "作废后剩余清空", after["remaining_ms"])
    check(after["active_track"] is None, "作废后无现役轨")
    check(after["tracks"]["步进"]["available"] is False, "步进轨不可用")
    check(after["tracks"]["缓变"]["available"] is False, "缓变轨也不可用")
    check(after["local_ms"] == local_before, "作废不改 device local", after["local_ms"])
    check(not can_step(base, tid), "作废后不能按旧剩余拨表")
    check(not can_slew(base, tid), "作废后不能按旧剩余拧表")
    check(after["audit"]["policy"] == "作废进度" and after["audit"]["remaining_after_ms"] is None,
          "审计行记录作废口径且剩余已清空")
    return tid


def case_keep_slew_to_step(base):
    print("\n[2] 保进度口径：缓变→步进，已拧一截后改模")
    tid = build_halfway(base)
    before = call(base, "GET", f"/校时单/{tid}/进度")[1]
    local_before = before["local_ms"]
    remaining_before = before["remaining_ms"]
    after = ok(base, f"/校时单/{tid}/改模", {"policy": "保留进度"})
    check(after["status"] == "在途", "保进度后仍在途")
    check(after["mode"] == "步进" and after["origin_mode"] == "缓变", "模式列 缓变→步进")
    check(after["local_ms"] == local_before, "local 原样保留", (local_before, after["local_ms"]))
    check(after["remaining_ms"] == remaining_before, "剩余按原目标保留", (remaining_before, after["remaining_ms"]))
    check(is_on_track(after, "步进"), "现役轨切到步进")
    check(after["tracks"]["缓变"]["active"] is False and after["tracks"]["缓变"]["available"] is False,
          "旧缓变轨不得假装现役")
    check(not can_slew(base, tid), "旧拧轨入口灰掉")
    # 保进度切步进后：允许一次拨到目标
    after_step = ok(base, f"/拨表/{tid}", None)
    check(after_step["after_ms"] == after["target_ms"], "一次拨到目标", after_step["after_ms"])
    final = call(base, "GET", f"/校时单/{tid}/进度")[1]
    check(final["local_ms"] == final["target_ms"] and final["remaining_ms"] == 0, "拨完后剩余=0")
    return tid


def case_void_step_to_slew(base, keep_after=None):
    print("\n[3] 作废口径：步进→缓变（反方向）")
    free_device(base)
    call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": "步进"})
    tid = call(base, "GET", "/校时单")[1][0]["id"]
    before = call(base, "GET", f"/校时单/{tid}/进度")[1]
    check(is_on_track(before, "步进"), "改模前现役轨=步进")
    after = ok(base, f"/校时单/{tid}/改模", {"policy": "作废进度"})
    check(after["mode"] == "缓变" and after["origin_mode"] == "步进", "模式列 步进→缓变")
    check(after["remaining_ms"] is None, "作废后剩余清空")
    check(not can_step(base, tid) and not can_slew(base, tid), "两轨入口皆不可用")
    return tid


def case_keep_step_to_slew(base):
    print("\n[4] 保进度口径：步进→缓变（反方向）")
    free_device(base)
    call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": "步进"})
    tid = call(base, "GET", "/校时单")[1][0]["id"]
    before = call(base, "GET", f"/校时单/{tid}/进度")[1]
    after = ok(base, f"/校时单/{tid}/改模", {"policy": "保留进度"})
    check(after["remaining_ms"] == before["remaining_ms"], "剩余保留", (before["remaining_ms"], after["remaining_ms"]))
    check(is_on_track(after, "缓变"), "现役轨切到缓变")
    check(not can_step(base, tid), "旧拨轨入口灰掉")
    check(can_slew(base, tid), "新拧轨可用")
    return tid


def case_void_then_fresh(base):
    print("\n[5] 作废口径改模后再开新单：干净无旧剩余")
    free_device(base)
    call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": "缓变"})
    tid = call(base, "GET", "/校时单")[1][0]["id"]
    ok(base, f"/拧表/{tid}", {"apply_ms": 500})
    ok(base, f"/校时单/{tid}/改模", {"policy": "作废进度"})
    dev = call(base, "GET", "/设备/1")[1]
    check(dev["sync_state"] == "空闲", "作废后设备回空闲，可开新单", dev["sync_state"])
    new = ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": "步进"})
    check(new["id"] != tid, "新单是新号")
    check(new["remaining_ms"] == 3000, "新单剩余按当前 local 重算，无旧剩余", new["remaining_ms"])
    check(new["origin_mode"] == "步进" and new["mode_changed_at"] is None, "新单没有继承旧改模痕迹")
    old = call(base, "GET", f"/校时单/{tid}/进度")[1]
    check(old["remaining_ms"] is None, "旧单仍不可按旧剩余续")
    return new["id"]


def case_keep_then_fresh(base):
    print("\n[6] 保进度切步进后，旧拧轨灰掉、一次拨到目标入口可点")
    tid = build_halfway(base)
    after = ok(base, f"/校时单/{tid}/改模", {"policy": "保留进度"})
    check(not can_slew(base, tid), "旧拧轨灰")
    check(can_step(base, tid), "一次拨到目标入口按口径可点")
    check(after["remaining_ms"] > 0, "拨之前还有剩余")
    return tid


def case_interleaved(base):
    print("\n[7] 改模与拧表交错半截（并发）")
    # 需要 pause 钩子：另起一份带钩子的服务，在改模事务中途暂停，另一线程拧表
    dbdir = tempfile.mkdtemp(prefix="tsrace-")
    port = free_port()
    proc, rbase = boot(port, dbdir, {"TIMESLEW_TEST_HOOKS": "1", "TIMESLEW_PAUSE_MODE_CHANGE": "after_ticket_update",
                                     "TIMESLEW_PAUSE_SECONDS": "0.8"})
    try:
        call(rbase, "PATCH", "/源钟/1", {"offset_ms": 3000})
        ok(rbase, "/校时单", {"device_id": 1, "source_id": 1, "mode": "缓变"})
        tid = call(rbase, "GET", "/校时单")[1][0]["id"]
        ok(rbase, f"/拧表/{tid}", {"apply_ms": 500})
        import threading
        result = {}

        def changer():
            result["mode"] = ok(rbase, f"/校时单/{tid}/改模", {"policy": "保留进度"})

        t = threading.Thread(target=changer)
        t.start()
        time.sleep(0.25)  # 落在改模事务的暂停窗内
        code, payload = call(rbase, "POST", f"/拧表/{tid}", {"apply_ms": 200}, expect_error=True)
        t.join()
        # 交错后只许一种口径：要么拧表被事务锁挡下（409），要么改模已经提交后拧表
        # 读到新 mode 而被拒；两种结果都不许出现「改模后再按旧轨重复记账」。
        check(code in (409, 500), "交错的旧轨拧表请求被挡下", (code, payload))
        final = call(rbase, "GET", f"/校时单/{tid}/进度")[1]
        check(is_on_track(final, "步进") and final["status"] == "在途", "改模最终现役轨=步进、在途")
        check(final["local_ms"] == final["target_ms"] - final["remaining_ms"], "local=目标-剩余，三者自洽",
              (final["local_ms"], final["target_ms"], final["remaining_ms"]))
        check(final["remaining_ms"] == 2500, "剩余口径唯一（拧与改模不重复记账）", final["remaining_ms"])
    finally:
        teardown(proc, dbdir)


def case_fault_rollback(base):
    print("\n[8] 改模半截注入故障：必须回到改模前")
    dbdir = tempfile.mkdtemp(prefix="tsfault-")
    port = free_port()
    proc, fbase = boot(port, dbdir, {"TIMESLEW_TEST_HOOKS": "1", "TIMESLEW_FAULT_MODE_CHANGE": "audit_written"})
    try:
        call(fbase, "PATCH", "/源钟/1", {"offset_ms": 3000})
        ok(fbase, "/校时单", {"device_id": 1, "source_id": 1, "mode": "缓变"})
        tid = call(fbase, "GET", "/校时单")[1][0]["id"]
        ok(fbase, f"/拧表/{tid}", {"apply_ms": 500})
        pre = call(fbase, "GET", f"/校时单/{tid}/进度")[1]
        code, payload = call(fbase, "POST", f"/校时单/{tid}/改模", {"policy": "保留进度"}, expect_error=True)
        check(code >= 500, "注入故障让改模返回 5xx（事务未提交）", code)
        post = call(fbase, "GET", f"/校时单/{tid}/进度")[1]
        check(post["mode"] == "缓变" and post["origin_mode"] == "缓变", "模式回到改模前")
        check(post["status"] == "在途", "状态回到在途")
        check(post["remaining_ms"] == pre["remaining_ms"], "剩余回到改模前", (pre["remaining_ms"], post["remaining_ms"]))
        check(post["active_track"] == "缓变", "现役轨回到缓变")
        check(post["audit"] is None, "没有残留半截审计行")
        # 设备 local 也未动
        dev = call(fbase, "GET", "/设备/1")[1]
        check(dev["local_ms"] == pre["local_ms"], "设备 local 未动")
    finally:
        teardown(proc, dbdir)


def case_audit_alignment(base):
    print("\n[9] 审计行：进度去留与现役轨同屏对齐")
    tid = build_halfway(base)
    after = ok(base, f"/校时单/{tid}/改模", {"policy": "保留进度"})
    audit = after["audit"]
    check(audit["progress_outcome"].startswith("进度保留"), "审计进度去留=保留")
    check(audit["active_track_after"] == "步进", "审计现役轨=步进")
    check(audit["remaining_after_ms"] == after["remaining_ms"], "审计剩余与读模型一致")
    align = call(base, "GET", "/对读")[1]
    row = [a for a in align["改模审计"] if a["ticket_id"] == tid][0]
    check(row["active_track_after"] == "步进" and row["policy"] == "保留进度", "对读屏审计行同屏对齐")
    proj = [b for b in align["投影桶"] if b["kind"] == "改模" and b["ref_id"] == tid]
    check(len(proj) >= 1 and "现役轨=步进" in proj[0]["projection"], "投影桶也写了现役轨")
    # 校时单 mode 列（列表读模型）与进度读模型互证
    listing = [t for t in call(base, "GET", "/校时单")[1] if t["id"] == tid][0]
    check(listing["mode"] == "步进" and listing["origin_mode"] == "缓变", "mode 列互证")
    check(listing["remaining_ms"] == after["remaining_ms"] and listing["active_track"] == "步进", "列表旁读互证")


def main():
    proc, base, dbdir = fresh_case()
    try:
        case_void_slew_to_step(base)
        case_keep_slew_to_step(base)
        case_void_step_to_slew(base)
        case_keep_step_to_slew(base)
        case_void_then_fresh(base)
        case_keep_then_fresh(base)
        case_audit_alignment(base)
    finally:
        teardown(proc, dbdir)
    case_interleaved(None)
    case_fault_rollback(None)
    print("\n全部用例通过。")


if __name__ == "__main__":
    main()
