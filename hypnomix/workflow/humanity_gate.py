"""The humanity gate for `hypnomix fix`: after a take is pitch-corrected, check that its feel survived.

A take that fails the budget (hypnomix humanity) is corrected again at half the amount, once. If it still fails the
correction is dropped and the take is listed as "left as performed: the fix cost too much feel".
Default on. `fix --no-humanity`, or the preference fix.humanity=off, turns it off (the way back).
"""
from pathlib import Path

LEFT = "left as performed: the fix cost too much feel"
FORCE_OFF = False      # set by `fix --no-humanity`
LEFT_OUT = []          # (track, take) pairs the gate dropped in this run; fix lists them at the end


def enabled(no_humanity=False):
    if no_humanity or FORCE_OFF:
        return False
    from hypnomix.workflow import prefs as P
    return str(P.get(P.load(), "fix.humanity", "on")).strip().lower() != "off"


def gate(take, dest, amount, rerun, on=None, track=""):
    """take: the original file; dest: the file just written from it; amount: the percent it was written at;
    rerun(percent) -> bool: write dest again at that percent (replacing it).
    Returns (keep, lines): keep False means dest was deleted and the take stays as performed."""
    if on is None:
        on = enabled()
    if not on:
        return True, []
    from hypnomix.ears import humanity as H
    try:
        res = H.check_files(str(take), str(dest), "vocal")
    except Exception as e:                              # a check that cannot run never blocks a fix
        return True, [f"humanity: not measured ({type(e).__name__}: {e})"]
    if res["ok"]:
        return True, ["humanity: " + H.text(res).splitlines()[0]]
    lines = ["humanity: over budget at " + f"{amount}%: " + "; ".join(i["words"] for i in res["items"] if not i["ok"])]
    half = max(1, int(amount) // 2)
    Path(dest).unlink(missing_ok=True)
    if rerun(half):
        try:
            res2 = H.check_files(str(take), str(dest), "vocal")
        except Exception as e:
            return True, lines + [f"humanity: the {half}% pass was not measured ({type(e).__name__}); kept"]
        if res2["ok"]:
            return True, lines + [f"humanity: shrunk to {half}%: " + H.text(res2).splitlines()[0]]
        lines.append(f"humanity: still over budget at {half}%: " + "; ".join(i["words"] for i in res2["items"] if not i["ok"]))
    Path(dest).unlink(missing_ok=True)
    LEFT_OUT.append((track, Path(take).name))
    return False, lines + [f"humanity: {Path(take).name}: {LEFT}"]
