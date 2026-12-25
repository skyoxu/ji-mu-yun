"""ADR-0041: locate the supervisor records for an observed native VDD call."""

from pathlib import Path

from scripts.workflow_unit_budget import identity, worker_input


def find_vdd_worker_run(
    root: Path, out: Path, *, prompt: str, output_name: str, stage: str,
    elapsed_seconds: float, read_rows,
) -> tuple[Path, Path, str] | None:
    """Return one event log, its run record, and the charged worker key."""
    directory = root / 'logs/workflow-unit-budgets/vdd' / identity(str(out))
    key = identity([str(out), 'worker', stage, worker_input(prompt, output_name)])
    label = 'VDD worker ' + stage
    event_suffix = '.events.jsonl'
    matches = []
    for events in sorted(directory.glob('*' + event_suffix)):
        rows = list(read_rows(events))
        for begin in rows:
            if (begin.get('event') != 'start' or begin.get('key') != key
                    or begin.get('label') != label or begin.get('container') is not False):
                continue
            ends = [r for r in rows if r.get('event') == 'end' and r.get('call') == begin.get('call')]
            if len(ends) == 1 and abs(ends[0]['at'] - begin['at'] - elapsed_seconds) < 0.1:
                matches.append(events)
    if len(matches) != 1:
        return None
    events = matches[0]
    receipt = events.with_name(events.name.removesuffix(event_suffix) + '.json')
    return events, receipt, key
