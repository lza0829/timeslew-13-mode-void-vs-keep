#!/usr/bin/env python3
"""剩余是否清空·对拍脚本。

同一「已拧一截后改模」夹具，两种口径并行跑：
  作废臂  → 剩余必须 None（已清空/单终结），且旧剩余不可按轨续；
  保留臂  → 剩余必须等于改模前剩余（local 不动、目标不动），且新轨可续。
两侧状态相反即算可核：逐字段对拍并打印一张对照表。

另附：缓变改步进、步进改缓变两向 × 两口径 = 四格，全部从同一夹具派生，
用「剩余 前 / 后 / 是否可续 / 现役轨」四列互相印证。

跑法：/tmp/tsvenv/bin/python /workspace/scripts/remaining_diff_checks.py
"""
from __future__ import annotations
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mode_change_checks as H  # noqa: E402


def snapshot(base, tid):
    p = H.call(base, "GET", f"/校时单/{tid}/进度")[1]
    return {
        "status": p["status"],
        "mode": p["mode"],
        "origin": p["origin_mode"],
        "local": p["local_ms"],
        "target": p["target_ms"],
        "remaining": p["remaining_ms"],
        "active_track": p["active_track"],
        "step_available": p["tracks"]["步进"]["available"],
        "slew_available": p["tracks"]["缓变"]["available"],
        "policy": p["progress_policy"],
    }


def prepare(base, mode):
    H.free_device(base)
    H.call(base, "PATCH", "/源钟/1", {"offset_ms": 3000})
    H.ok(base, "/校时单", {"device_id": 1, "source_id": 1, "mode": mode})
    tid = H.call(base, "GET", "/校时单")[1][0]["id"]
    if mode == "缓变":
        for _ in range(2):  # 拧到 2000 剩余（3000-2*500）
            H.ok(base, f"/拧表/{tid}", {"apply_ms": 500})
    return tid


def run_arm(base, mode, policy):
    tid = prepare(base, mode)
    before = snapshot(base, tid)
    H.ok(base, f"/校时单/{tid}/改模", {"policy": policy})
    after = snapshot(base, tid)
    return before, after


def expect(before, after, policy):
    if policy == "作废进度":
        return (
            after["status"] != "在途"
            and after["remaining"] is None
            and after["active_track"] is None
            and not after["step_available"]
            and not after["slew_available"]
            and after["local"] == before["local"]
        )
    return (
        after["status"] == "在途"
        and after["remaining"] == before["remaining"]
        and after["local"] == before["local"]
        and after["target"] == before["target"]
        and after["active_track"] == ("步进" if before["mode"] == "缓变" else "缓变")
    )


def table(rows):
    print("\n  方向        口径       剩余前    剩余后      现役轨后      可续径")
    for mode, policy, b, a in rows:
        rem_b = "—" if b["remaining"] is None else b["remaining"]
        rem_a = "已清空" if a["remaining"] is None else a["remaining"]
        track = a["active_track"] or "无"
        how = "—" if a["active_track"] is None else a["active_track"]
        print(f"  {mode}→{('步进' if mode=='缓变' else '缓变')}  {policy:<6} {str(rem_b):>6}   {str(rem_a):>8}   {track:<10} {how}")


def main():
    proc, base, dbdir = H.fresh_case()
    rows = []
    try:
        for mode in ("缓变", "步进"):
            for policy in ("作废进度", "保留进度"):
                print(f"\n[对拍] {mode} × {policy}")
                before, after = run_arm(base, mode, policy)
                okflag = expect(before, after, policy)
                H.check(okflag, f"{mode}×{policy} 剩余口径符合预期",
                        (before["remaining"], after["remaining"], after["status"]))
                # 两侧相反可核：作废必清空，保留必仍在
                if policy == "作废进度":
                    H.check(after["remaining"] is None, "作废臂：剩余已清空")
                else:
                    H.check(after["remaining"] == before["remaining"],
                            "保留臂：剩余仍在且等于前值", (before["remaining"], after["remaining"]))
                rows.append((mode, policy, before, after))
        table(rows)
        # 交叉：作废臂 vs 保留臂 在同一方向上状态相反
        for mode in ("缓变", "步进"):
            void_a = [r for r in rows if r[0] == mode and r[1] == "作废进度"][0][3]
            keep_a = [r for r in rows if r[0] == mode and r[1] == "保留进度"][0][3]
            H.check((void_a["remaining"] is None) != (keep_a["remaining"] is None),
                    f"{mode} 两臂剩余清空状态相反（可对拍）")
            H.check((void_a["active_track"] is None) != (keep_a["active_track"] is None),
                    f"{mode} 两臂现役轨有无相反（可对拍）")
    finally:
        H.teardown(proc, dbdir)
    print("\n剩余对拍全部通过。")


if __name__ == "__main__":
    main()
