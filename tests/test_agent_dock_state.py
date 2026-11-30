from __future__ import annotations

import sys
from pathlib import Path

ADDON_DIR = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "ads_agent_bridge"
    / "addon"
    / "AdsAgentBridge"
)
if str(ADDON_DIR) not in sys.path:
    sys.path.insert(0, str(ADDON_DIR))

from context import RemoteStagingQueue  # noqa: E402


def test_remote_staging_queue_observer_and_execution_lifecycle():
    q = RemoteStagingQueue()
    events = []
    q.subscribe(lambda snap: events.append((snap["state"], len(snap["groups"]), len(snap["history"]))))

    q.upsert_group(
        {
            "cellview": "MMIC_LNA_lib:LNA:layout",
            "selection": [{"id": "X1", "type": "instance"}, {"id": "X3", "type": "instance"}],
            "note": "优化 8-12 GHz 匹配",
        }
    )
    q.upsert_group(
        {
            "cellview": "MMIC_LNA_lib:LNA:layout",
            "selection": [{"id": "X2", "type": "instance"}],
            "note": "锁死 FET 核心管",
        }
    )
    assert events[-1] == ("collecting", 2, 0)

    q.dispatch()
    assert events[-1] == ("dispatched", 2, 0)

    # Record running -> succeeded -> reverted, and a failed run
    q.record_execution(
        "p-ok",
        status="running",
        summary="优化 X1/X3 螺旋电感",
        cellview="MMIC_LNA_lib:LNA:layout",
        groups=q.snapshot()["groups"],
    )
    q.record_execution(
        "p-ok",
        status="succeeded",
        summary="优化 X1/X3 螺旋电感",
        cellview="MMIC_LNA_lib:LNA:layout",
        elapsed_ms=18.4,
        rollback_ready=True,
    )
    q.record_execution(
        "p-fail",
        status="failed",
        summary="调整偏置参数",
        cellview="MMIC_LNA_lib:LNA:layout",
        elapsed_ms=4.1,
        error="target_changed: active workspace mismatch",
        rollback_ready=False,
    )

    snap = q.snapshot()
    assert len(snap["history"]) == 2
    assert snap["history"][0]["patch_id"] == "p-fail"
    assert snap["history"][0]["status"] == "failed"
    assert "target_changed" in snap["history"][0]["error"]
    assert snap["history"][1]["patch_id"] == "p-ok"
    assert snap["history"][1]["status"] == "succeeded"
    assert snap["history"][1]["rollback_ready"] is True

    reverted = q.mark_reverted("p-ok", elapsed_ms=0.62)
    assert reverted is not None
    assert reverted["status"] == "reverted"
    assert reverted["rollback_ready"] is False
    assert reverted["revert_elapsed_ms"] == 0.62
