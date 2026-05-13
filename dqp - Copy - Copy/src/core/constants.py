from enum import Enum

class Status(Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    INFO = "INFO"

DEFAULT_THRESHOLD_PCT: float = 0.90  # minimum pass-ratio to reach PASS
WARN_DELTA: float            = 0.10  # band below threshold that yields WARN
MAX_FAILED_ROWS_SAMPLE: int  = 100_000  # store all failing rows per rule per scan

# Synthetic column injected into every DataFrame before it is registered with
# DuckDB.  When a SQL rule does `SELECT *`, this column rides along into the
# rule's output and gives the engine an unambiguous per-source-row identifier
# to use as row_pk — no composite-PK gymnastics needed, no ambiguity when
# multiple rows share a natural key (e.g. fan-out in Rapport_Detail_participation).
#
# The column is always the pandas integer index of the source row, stringified
# so the UI's integer-index fast path in _resolve_source_rows picks it up
# directly via .iloc[int(pk)] — no fragment matching required.
SRC_ROW_IDX_COL: str = "__src_row_idx__"

def classify_status(
    pass_ratio: float,
    threshold: float,
    warn_delta: float = WARN_DELTA,
) -> str:
    """Return the DQ status string for a given pass_ratio vs threshold.

    PASS : pass_ratio >= threshold
    WARN : threshold - warn_delta <= pass_ratio < threshold
    FAIL : pass_ratio < threshold - warn_delta

    Single source of truth -- engine.py must not re-implement this.
    """
    if pass_ratio >= threshold:
        return Status.PASS.value
    if pass_ratio >= threshold - warn_delta:
        return Status.WARN.value
    return Status.FAIL.value

PRIMARY_GREEN = "#009639"
PRIMARY_BLUE  = "#0054A6"
WARNING_COLOR = "#F59E0B"
ERROR_COLOR   = "#EF4444"
GRAY_COLOR    = "#6B7280"

STATUS_COLORS: dict = {
    Status.PASS.value: PRIMARY_GREEN,
    Status.WARN.value: WARNING_COLOR,
    Status.FAIL.value: ERROR_COLOR,
    Status.INFO.value: PRIMARY_BLUE,
}
