"""Keputusan alarm mengikuti hasil akhir, tanpa membaca teks log."""


def decide(state, outcome, config):
    if outcome in ("BUSY", "COMPLETE"):
        return None
    if outcome == "SUCCESS":
        if state.recovered:
            return "RECOVERED" if config.recovery else None
        return "SUCCESS" if config.success else None
    return state.event or "TRANSFER_FAILED"


def incident_scope(state):
    return f"{state.env}/trans_gadai/{state.day}"


def incident_key(state, event):
    return f"{incident_scope(state)}/{state.root or 'startup'}/{event}"
