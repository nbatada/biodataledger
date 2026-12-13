"""Tiny synthetic calculation used by the fresh-session demonstration."""
import csv
from pathlib import Path


def calculate(inputs, params, seeds, outputs):
    with open(inputs[0], newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    total = sum(int(row['value']) for row in rows)
    Path(outputs[0]).write_text(f'metric,value\ntotal,{total}\n', encoding='utf-8')
    Path(outputs[1]).write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="80">'
        f'<text x="10" y="40">Synthetic total: {total}</text></svg>', encoding='utf-8')
