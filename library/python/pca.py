PURPOSE = "Sample PCA scatter fitted from a feature-by-sample matrix"
INPUTS = "1: CSV/TSV matrix, first column feature id, one column per sample; optional 2: sample table whose first column is the sample id"
OUTPUTS = "1: figure (format from extension); optional 2: plot table CSV of sample coordinates and percent variance"
PLOT_TABLE_OUTPUT = 2
LIMITATIONS = "Linear PCA on the top-variance features of the values given; no normalization beyond optional log1p and scaling"
PARAMS = {"n_top_var": 500, "log1p": False, "scale": False, "pcs": [1, 2], "color_by": "", "label": False,
          "exclude": [], "title": "", "font_size": 10, "point_size": 40, "width": 5, "height": 4}


def run(inputs, params, seeds, outputs):
    import numpy as np
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from biodataledger import pl
    p = params
    def read(path, **options):
        frame = pd.read_csv(path, sep="\t" if path.endswith((".tsv", ".txt")) else ",", **options)
        return frame.set_index(frame.columns[0])
    matrix = read(inputs[0], converters={0: str})
    matrix = matrix.drop(columns=[s for s in p["exclude"] if s in matrix.columns]).astype(float)
    if p["log1p"]:
        matrix = np.log1p(matrix)
    matrix = matrix.loc[matrix.var(axis=1).sort_values(ascending=False, kind="mergesort").index[:p["n_top_var"]]]
    x = matrix.T.values - matrix.T.values.mean(axis=0)
    if p["scale"]:
        sd = x.std(axis=0, ddof=1)
        x = x[:, sd > 0] / sd[sd > 0]
    u, s, vt = np.linalg.svd(x, full_matrices=False)
    scores = u * s * np.sign(vt[np.arange(len(vt)), np.abs(vt).argmax(axis=1)])
    variance = 100 * s ** 2 / (s ** 2).sum()
    a, b = p["pcs"][0] - 1, p["pcs"][1] - 1
    xn, yn = "PC%d" % (a + 1), "PC%d" % (b + 1)
    table = pd.DataFrame({"sample": matrix.columns, xn: scores[:, a], yn: scores[:, b]})
    if len(inputs) > 1 and p["color_by"]:
        table[p["color_by"]] = read(inputs[1], dtype=str).reindex(table["sample"])[p["color_by"]].values
    plt.rcParams.update({"font.size": p["font_size"]})
    fig, ax = plt.subplots(figsize=(p["width"], p["height"]))
    pl.pca(table, x=xn, y=yn, sample_id="sample", label_samples=p["label"], color=p["color_by"] or None,
           variance_percent=[round(variance[a], 1), round(variance[b], 1)], size=p["point_size"], ax=ax)
    ax.set_title(p["title"])
    fig.tight_layout()
    fig.savefig(outputs[0])
    plt.close(fig)
    if len(outputs) > 1:
        table.assign(pct_var_x=variance[a], pct_var_y=variance[b]).to_csv(outputs[1], index=False)


def test(directory):
    import pandas as pd
    from pathlib import Path
    d = Path(directory)
    pd.DataFrame({"gene": ["g1", "g2", "g3"], "001": [1, 10, 5], "002": [2, 9, 5], "003": [9, 1, 5], "004": [10, 2, 5],
                  "005": [100, 100, 100]}).to_csv(d / "m.csv", index=False)
    pd.DataFrame({"sample": ["001", "002", "003", "004"], "group": ["a", "a", "b", "b"]}).to_csv(d / "s.csv", index=False)
    run([str(d / "m.csv"), str(d / "s.csv")], dict(PARAMS, color_by="group", exclude=["005"], scale=True), None,
        [str(d / "p.pdf"), str(d / "p.csv")])
    out = pd.read_csv(d / "p.csv", dtype={"sample": str})
    assert list(out["sample"]) == ["001", "002", "003", "004"] and list(out["group"]) == ["a", "a", "b", "b"]
    assert out["pct_var_x"][0] > 95 and len(set((out["PC1"][:2] > 0))) == 1 and (out["PC1"][2:] > 0).ne(out["PC1"][0] > 0).all(), out
