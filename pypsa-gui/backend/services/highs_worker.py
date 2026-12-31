"""
Solve one HiGHS model in a child process.

`services.solver.own_process` starts `solve_on` in a `spawn` multiprocessing child, so that ending the solve is ending
a process. A child, not a `sys.executable` subprocess: a frozen desktop build is its own `sys.executable`, and its
entry point already hands spawn children to `multiprocessing.freeze_support()` (`desktop/gui.py`). Light on purpose:
numpy and highspy only, so a start costs a fraction of a second.

Both ways a message is one JSON line and the arrays it names, as plain bytes: nothing in it is ever executed.
"""

from __future__ import annotations

import json
import os
import signal
import threading

import numpy as np

#: The vectors of a model that go with their own type, in the order of `HighsLp`.
MODEL = {
    "col_cost": np.float64,
    "col_lower": np.float64,
    "col_upper": np.float64,
    "row_lower": np.float64,
    "row_upper": np.float64,
    "start": np.int32,
    "index": np.int32,
    "value": np.float64,
    "integrality": np.int32,
    "q_start": np.int32,
    "q_index": np.int32,
    "q_value": np.float64,
    "begin": np.float64,
}
#: The vectors of an answer. Those of a column are as long as the model has columns, those of a row as it has rows.
ANSWER = ("col_value", "col_dual", "row_value", "row_dual")


def send(conn, head: dict, arrays) -> None:
    """``arrays`` gives (name, array), one at a time, so that only one copy is held while it goes."""
    conn.send_bytes(json.dumps(head).encode())
    for name, array in arrays:
        conn.send_bytes(name.encode())
        array = np.ascontiguousarray(array)
        conn.send_bytes(memoryview(array).cast("B") if array.size else b"")
    conn.send_bytes(b"")  # the end: a message without it is not whole


def receive(conn, types: dict) -> tuple[dict, dict[str, np.ndarray]]:
    """The message, or ValueError for one that holds something else. EOFError when it ends early."""
    head = json.loads(conn.recv_bytes(1 << 20))
    if not isinstance(head, dict):
        raise ValueError("not a message")
    arrays = {}
    while name := conn.recv_bytes(64).decode():
        if name not in types or name in arrays:
            raise ValueError("not a message")
        arrays[name] = np.frombuffer(conn.recv_bytes(), dtype=types[name])
    return head, arrays


def _model(head: dict, a: dict):
    import highspy

    model = highspy.HighsModel()
    lp = model.lp_
    lp.num_col_, lp.num_row_ = head["cols"], head["rows"]
    lp.sense_ = highspy.ObjSense(head["sense"])
    lp.offset_ = head["offset"]
    lp.col_cost_, lp.col_lower_, lp.col_upper_ = (
        a["col_cost"],
        a["col_lower"],
        a["col_upper"],
    )
    lp.row_lower_, lp.row_upper_ = a["row_lower"], a["row_upper"]
    m = lp.a_matrix_
    m.num_col_, m.num_row_ = head["cols"], head["rows"]
    m.format_ = highspy.MatrixFormat(head["format"])
    m.start_, m.index_, m.value_ = a["start"], a["index"], a["value"]
    if a["integrality"].size:
        lp.integrality_ = [highspy.HighsVarType(int(k)) for k in a["integrality"]]
    q = model.hessian_
    q.dim_ = head["q_dim"]
    q.format_ = highspy.HessianFormat(head["q_format"])
    if head["q_dim"]:
        q.start_, q.index_, q.value_ = a["q_start"], a["q_index"], a["q_value"]
    return model


def _leave_with(conn) -> None:
    """End this process as soon as the app's end of the pipe is gone: no solve outlives its app."""
    try:
        conn.recv_bytes(1)
    except (EOFError, OSError):
        pass
    os._exit(1)


def solve_on(conn) -> None:
    """The child's entry: read the model, solve it, send the answer, exit."""
    signal.signal(
        signal.SIGINT, signal.SIG_IGN
    )  # Ctrl-C in a terminal is the app's to act on
    import highspy

    os.environ.clear()  # nothing here needs the app's settings
    try:
        head, arrays = receive(conn, MODEL)
    except (EOFError, OSError):
        return
    threading.Thread(target=_leave_with, args=(conn,), daemon=True).start()
    h = highspy.Highs()
    for key, value in head["options"].items():
        h.setOptionValue(key, value)
    h.passModel(_model(head, arrays))
    if arrays["begin"].size:
        begin = highspy.HighsSolution()
        begin.col_value = arrays["begin"]
        h.setSolution(begin)
    del arrays
    h.run()
    info, solution = h.getInfo(), h.getSolution()
    figures = {k: getattr(info, k) for k in dir(info) if not k.startswith("_")}
    answer = {
        "status": int(h.getModelStatus()),
        "objective": h.getObjectiveValue(),
        "runtime": h.getRunTime(),
        "value_valid": bool(solution.value_valid),
        "dual_valid": bool(solution.dual_valid),
        "info": {k: v for k, v in figures.items() if isinstance(v, (bool, int, float))},
    }
    try:
        send(
            conn,
            answer,
            ((k, np.asarray(getattr(solution, k), dtype=np.float64)) for k in ANSWER),
        )
    except OSError:
        pass  # the app has gone
    os._exit(0)
