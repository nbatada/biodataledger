# Rerun a figure with a changed parameter

Small figure changes such as a larger font, the legend at the bottom or one
sample left out should not need a search or new code. If the figure was made by
`run_analysis`, BioDataLedger already holds its exact code, inputs, params and
seeds. `bdl-rerun` runs that stored code again with the params you change and
records the new figure.

```sh
bdl-recipe FIG-012@1                          # everything needed to redraw it, as JSON
bdl-rerun FIG-012@1 --set legend=bottom --set font_size=14
```

Both commands take `--project DIR` (default: the current directory). A value is
read as JSON when it parses, otherwise as text, so `--set exclude='["S7"]'`
passes a list. An R figure is rerun through `Rscript`, so the R package must be
installed for it.

The same calls in a session:

```python
from biodataledger.recipe import recipe, rerun_figure
rerun_figure(p, "FIG-012@1", {"legend": "bottom"})
```

```r
bdl_rerun_figure(p, "FIG-012@1", list(legend.position = "bottom"))
```

## Make figures rerunnable

Write the plotting step as its own analysis whose input is the plot-ready table,
and read every choice you may want to change from `params`:

```r
run <- function(inputs, params, seeds, outputs) {
  table <- read.csv(inputs[[1]])
  table <- table[!table$sample %in% unlist(params$exclude), ]
  plot <- ggplot2::ggplot(table, ggplot2::aes(x, y)) + ggplot2::geom_point() +
    ggplot2::theme_classic(base_size = params$font_size) +
    ggplot2::theme(legend.position = params$legend.position)
  ggplot2::ggsave(outputs[[1]], plot, width = 6, height = 4)
}
```

```r
plot_ref <- p$register_analysis("Volcano plot", list(table_ref), code = "plot_volcano.R",
  method = "ggplot2 volcano", params = list(font_size = 11, legend.position = "right", exclude = list()))
p$run_analysis(plot_ref, "run", list(list(path = "figures/volcano.pdf", kind = "figure", type = "volcano")))
```

Only recorded param names can be set. Any other name fails with
`PARAM_NOT_EXPOSED` and lists the names that exist. For a change no param covers,
`bdl-recipe` gives the stored code path and snapshot, inputs and params in one
call. Edit that script, and record the edit as a new analysis revision.

## What a rerun records

- A new revision of the plotting analysis with the merged params, a
  `figure_rerun` detail naming the previous figure and what changed, and a reason
  such as `rerun FIG-012@1 with {"legend": "bottom"}`.
- A new run receipt from the stored code snapshot, even if the script on disk
  changed since. Inputs are SHA-256 verified first.
- New output files next to the old ones (`volcano-r2.pdf`, then `-r3`) and a new
  FIG ref. The old figure and files are untouched.

`bdl-recipe` on the new figure shows `rerun_of`, so the chain can be followed
back.

## Limits

- Only the plotting step is rerun. Leaving a sample out of the plot does not
  redo normalization, filtering or statistics computed upstream. The output's
  `upstream_not_rerun` lists the producer analyses of the plot's inputs. If the
  sample must be removed upstream, rerun those steps first; that is a new
  result, not a restyle.
- Figures registered with `register_figure` instead of `run_analysis` have no
  run receipt and are not rerunnable. `bdl-recipe` says why.
- Like `run_analysis`, a rerun saves all pending edits of the open project.
