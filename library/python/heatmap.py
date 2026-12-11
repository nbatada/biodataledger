PURPOSE = "Clustered heatmap of selected or top-variance features across samples"
INPUTS = "1: CSV/TSV matrix, first column feature id, one column per sample"
OUTPUTS = "1: figure (format from extension); optional 2: plot table CSV of the plotted values in plotted order"
PLOT_TABLE_OUTPUT = 2
LIMITATIONS = "Row z-scores and average-linkage Euclidean clustering on the plotted values; no statistical feature selection"
PARAMS = {"features": [], "n_top_var": 50, "log1p": False, "zscore": True, "cluster_rows": True, "cluster_cols": True,
          "exclude": [], "cmap": "RdBu_r", "title": "", "font_size": 8, "width": 6, "height": 6}


def run(inputs, params, seeds, outputs):
    import numpy as np
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.cluster.hierarchy import leaves_list, linkage
    from biodataledger import pl
    p = params
    matrix = pd.read_csv(inputs[0], sep="\t" if inputs[0].endswith((".tsv", ".txt")) else ",", index_col=0,
                         converters={0: str})
    matrix = matrix.drop(columns=[s for s in p["exclude"] if s in matrix.columns]).astype(float)
    if p["log1p"]:
        matrix = np.log1p(matrix)
    if p["features"]:
        matrix = matrix.loc[[f for f in p["features"] if f in matrix.index]]
    else:
        matrix = matrix.loc[matrix.var(axis=1).sort_values(ascending=False, kind="mergesort").index[:p["n_top_var"]]]
    if p["zscore"]:
        matrix = matrix.sub(matrix.mean(axis=1), axis=0).div(matrix.std(axis=1).replace(0, 1), axis=0)
    if p["cluster_rows"] and len(matrix) > 2:
        matrix = matrix.iloc[leaves_list(linkage(matrix.values, "average"))]
    if p["cluster_cols"] and matrix.shape[1] > 2:
        matrix = matrix.iloc[:, leaves_list(linkage(matrix.values.T, "average"))]
    limit = float(np.abs(matrix.values).max()) if p["zscore"] else None
    plt.rcParams.update({"font.size": p["font_size"]})
    fig, ax = plt.subplots(figsize=(p["width"], p["height"]))
    pl.heatmap(matrix, value_label="row z-score" if p["zscore"] else "value", cmap=p["cmap"],
               vmin=-limit if limit else None, vmax=limit or None, ax=ax)
    ax.tick_params(axis="x", labelrotation=90)
    ax.set_title(p["title"])
    fig.tight_layout()
    fig.savefig(outputs[0])
    plt.close(fig)
    if len(outputs) > 1:
        matrix.to_csv(outputs[1])


def test(directory):
    import pandas as pd
    from pathlib import Path
    d = Path(directory)
    pd.DataFrame({"gene": ["001", "002", "003", "004"], "S1": [1, 9, 1, 5], "S2": [9, 1, 9, 5], "S3": [1, 9, 2, 5],
                  "S4": [9, 1, 8, 5]}).to_csv(d / "m.csv", index=False)
    run([str(d / "m.csv")], dict(PARAMS, features=["001", "002", "003", "missing"]), None, [str(d / "h.pdf"), str(d / "h.csv")])
    out = pd.read_csv(d / "h.csv", index_col=0, dtype={0: str})
    assert sorted(out.index) == ["001", "002", "003"] and abs(out.loc["001"].mean()) < 1e-9
    assert abs(list(out.columns).index("S1") - list(out.columns).index("S3")) == 1, out
