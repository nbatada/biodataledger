PURPOSE = "Violin plots of per-cell QC metrics grouped by sample, with optional threshold lines"
INPUTS = "1: CSV/TSV with one row per cell (e.g. exported obs) holding the group column and metric columns"
OUTPUTS = "1: figure (format from extension); optional 2: plot table CSV of per-group count, median and cells outside thresholds"
LIMITATIONS = "Displays metrics as given; thresholds are drawn and counted, never applied to data"
PARAMS = {"group_by": "sample_id", "metrics": ["n_genes_by_counts", "total_counts", "pct_counts_mt"], "log_scale": [],
          "thresholds": {}, "exclude": [], "ncol": 3, "title": "", "font_size": 8, "width": 9, "height": 3}


def run(inputs, params, seeds, outputs):
    import math
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from biodataledger import pl
    p = params
    cells = pd.read_csv(inputs[0], sep="\t" if inputs[0].endswith((".tsv", ".txt")) else ",")
    cells[p["group_by"]] = cells[p["group_by"]].astype(str)
    cells = cells[~cells[p["group_by"]].isin(p["exclude"])]
    groups = sorted(cells[p["group_by"]].unique())
    plt.rcParams.update({"font.size": p["font_size"]})
    rows = math.ceil(len(p["metrics"]) / p["ncol"])
    fig, axes = plt.subplots(rows, p["ncol"], figsize=(p["width"], p["height"] * rows), squeeze=False)
    summary = []
    for ax, metric in zip(axes.flat, p["metrics"]):
        part = cells.dropna(subset=[metric])
        pl.violin_qc(part, group=p["group_by"], value=metric, value_label=metric,
                     group_order=[g for g in groups if g in set(part[p["group_by"]])], ax=ax)
        ax.tick_params(axis="x", labelrotation=90)
        if metric in p["log_scale"]:
            ax.set_yscale("log")
        low, high = p["thresholds"].get(metric) or [None, None]
        for line in (low, high):
            if line is not None:
                ax.axhline(line, color="red", lw=0.7, ls="--")
        for g in groups:
            v = part.loc[part[p["group_by"]] == g, metric]
            outside = int((v < low).sum() if low is not None else 0) + int((v > high).sum() if high is not None else 0)
            summary.append({"group": g, "metric": metric, "n": len(v), "median": float(v.median()), "outside": outside})
    for ax in list(axes.flat)[len(p["metrics"]):]:
        ax.set_visible(False)
    fig.suptitle(p["title"])
    fig.tight_layout()
    fig.savefig(outputs[0])
    plt.close(fig)
    if len(outputs) > 1:
        pd.DataFrame(summary).to_csv(outputs[1], index=False)


def test(directory):
    import pandas as pd
    from pathlib import Path
    d = Path(directory)
    pd.DataFrame({"sample_id": ["A"] * 4 + ["B"] * 4 + ["C"] * 2, "total_counts": [100, 200, 300, 5000, 150, 250, 350, 450, 1, 1],
                  "pct_counts_mt": [None, None, None, None, 1, 2, 3, 4, 50, 50]}).to_csv(d / "obs.csv", index=False)
    run([str(d / "obs.csv")], dict(PARAMS, metrics=["total_counts", "pct_counts_mt"], ncol=2, exclude=["C"],
                                   thresholds={"total_counts": [150, 1000], "pct_counts_mt": [None, 20]}),
        None, [str(d / "q.pdf"), str(d / "q.csv")])
    out = pd.read_csv(d / "q.csv").set_index(["group", "metric"])
    assert out.loc[("A", "total_counts"), "outside"] == 2 and out.loc[("A", "pct_counts_mt"), "n"] == 0
    assert out.loc[("B", "total_counts"), "median"] == 300 and "C" not in out.index.get_level_values(0), out
