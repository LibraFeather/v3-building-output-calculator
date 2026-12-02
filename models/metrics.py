"""Unavailable calculation results and their historical table representation."""
from enum import Enum, auto


class MissingReason(Enum):
    NO_WORKFORCE = auto()
    NONPOSITIVE_INPUT = auto()
    ZERO_CONSTRUCTION = auto()
    UNKNOWN_UNIT_SIZE = auto()


def table_metrics(row):
    values = row['processed_data'].copy()
    for key, reason in row.get('metric_issues', {}).items():
        values[key] = '需单位规模数据' if reason is MissingReason.UNKNOWN_UNIT_SIZE else 'Null'
    return values
