# Script library

A script library holds versioned, tested scripts for routine plots and analyses,
reused across projects. An agent lists the scripts, runs one with data refs and
params, and BioDataLedger records the exact script version that made each figure.
The agent does not search or read the library's code.

## Use a script

Set the library once, for example in your shell profile:

```sh
export BDL_SCRIPT_LIBRARY=~/git/lib/bdl_scripts
```

List the scripts. Each entry gives name, version, language, purpose, inputs,
outputs, the params with their defaults, and the last change note:

```sh
bdl-scripts                  # or: bdl-scripts list --language R
```

Run one in the project directory. Inputs are exact data refs or current purposes.
`--set` accepts only listed params. The first `--out` is the figure; an optional
second is the plot table:

```sh
bdl-scripts run volcano --input DATA-003@1 --set p_cutoff=0.01 --out volcano.pdf --out volcano.csv
bdl-scripts run volcano@1 --input de_table      # pin an earlier version
bdl-scripts run pca --language R --input counts --input samples --set color_by=group
```

In a live session, use the same calls natively:

```python
from biodataledger.library import run_script
run_script(p, "volcano", ["DATA-003@1"], {"p_cutoff": 0.01})
```

```r
bdl_run_script(p, "volcano", list("DATA-003@1"), list(p_cutoff = 0.01))
```

`run_script` adopts the library version into the project with `register_helper_from`,
saves the project, registers an analysis with all params (defaults plus overrides) and
`helper_refs`, and runs the retained snapshot through `run_analysis`. The figure is
then rerunnable with `bdl-rerun FIG-ID@REV --set name=value` ([recipes](RECIPES.md)).
By default you get the library's current version. That choice is recorded exactly
and can be pinned with `name@VERSION`.

## Improve a script

Edit the script, then publish it with a note saying what changed and why:

```sh
bdl-scripts publish volcano.py --note "label only significant hits"
```

Publishing runs the script's own `test` function first and refuses on failure.
It copies the file into the library and records a new version. Projects never
upgrade silently. To see which figures were made with an older version:

```sh
bdl-scripts outdated
```

For existing libraries, publish the updated volcano script as a new version to preserve numeric-looking feature IDs such as `001`. Use `bdl-scripts outdated` to identify figures made with an earlier version. Rerun selected figures with the corrected script and their recorded parameters. A recipe rerun uses the originally recorded script version.

## Write a script

One file, Python or R, defining `PURPOSE`, `INPUTS`, `OUTPUTS`, `LIMITATIONS`,
`PARAMS` (defaults), `run(inputs, params, seeds, outputs)` and `test(directory)`.
`run` receives input paths and writes `outputs[0]` (and `outputs[1]` if given).
Every visual or analytical choice an agent may need to change belongs in `PARAMS`.
Declare `PLOT_TABLE_OUTPUT = 2` in Python or `PLOT_TABLE_OUTPUT <- 2L` in R when
the second output contains the plotted values. Publishing records this declaration
with the script version. When the run requests that second output as a result,
the figure links to that exact result. The PCA, heatmap and volcano starters
declare a plot table. The QC violin starter produces a separate summary.
The starter scripts in [library/python](../library/python) and [library/R](../library/R)
draw with the existing `biodataledger.pl` and `bdl_pl_*` renderers.

| Script | What it does |
| --- | --- |
| `pca` | Fits PCA on top-variance features of a feature-by-sample matrix |
| `volcano` | Plots a DE table and labels the top hits |
| `heatmap` | Z-scores and clusters selected or top-variance features |
| `qc_violin` | Plots per-cell QC metrics by sample, with threshold counts |

## Limits

- One file per script; imports are not captured.
- `bdl-scripts list` shows active scripts in the library ledger, with no cap.
- Published versions are what run, not the working files in the library folder.
- A passing test shows the script still does what its test checks. It is not
  scientific validation.
