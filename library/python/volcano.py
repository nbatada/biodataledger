PURPOSE = "Volcano plot from a differential-expression table"
INPUTS = "1: CSV/TSV with one row per feature, a log2 fold-change column and an adjusted p-value column"
OUTPUTS = "1: figure (format from extension); optional 2: plot table CSV with a status column (up, down, ns)"
PLOT_TABLE_OUTPUT = 2
LIMITATIONS = "Plots supplied statistics only; never tests or adjusts p-values. Thresholds are inclusive"
PARAMS = {"logfc_col": "log2FoldChange", "p_col": "padj", "label_col": "", "contrast": "", "logfc_cutoff": 1.0,
          "p_cutoff": 0.05, "zero_p_floor": None, "top_labels": 10, "exclude": [], "font_size": 10, "width": 5, "height": 4}


def run(inputs, params, seeds, outputs):
    import numpy as np
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from biodataledger import pl
    p = params
    sep = "\t" if inputs[0].endswith((".tsv", ".txt")) else ","
    label = p["label_col"] or pd.read_csv(inputs[0], sep=sep, nrows=0).columns[0]
    table = pd.read_csv(inputs[0], sep=sep, converters={label: str})
    table = table[~table[label].astype(str).isin(p["exclude"])].dropna(subset=[p["logfc_col"], p["p_col"]])
    hit = table[p["p_col"]] <= p["p_cutoff"]
    table["status"] = np.where(hit & (table[p["logfc_col"]] >= p["logfc_cutoff"]), "up",
                               np.where(hit & (table[p["logfc_col"]] <= -p["logfc_cutoff"]), "down", "ns"))
    plt.rcParams.update({"font.size": p["font_size"]})
    fig, ax = plt.subplots(figsize=(p["width"], p["height"]))
    pl.volcano(table, log2fc=p["logfc_col"], padj=p["p_col"], contrast=p["contrast"] or p["logfc_col"],
               lfc_threshold=p["logfc_cutoff"], padj_threshold=p["p_cutoff"], zero_p_floor=p["zero_p_floor"], ax=ax)
    for _, row in table[table["status"] != "ns"].nsmallest(p["top_labels"], p["p_col"]).iterrows():
        y = -np.log10(row[p["p_col"]] or p["zero_p_floor"])
        ax.annotate(str(row[label]), (row[p["logfc_col"]], y), fontsize=p["font_size"] * 0.7)
    fig.tight_layout()
    fig.savefig(outputs[0])
    plt.close(fig)
    if len(outputs) > 1:
        table.to_csv(outputs[1], index=False)


def test(directory):
    import pandas as pd
    from pathlib import Path
    d = Path(directory)
    pd.DataFrame({"gene": ["1", "002", "001", "004", "005"], "log2FoldChange": [3.0, -2.5, 0.2, 4.0, 1.5],
                  "padj": [1e-10, 1e-4, 1e-6, 0.2, None]}).to_csv(d / "de.csv", index=False)
    run([str(d / "de.csv")], dict(PARAMS, exclude=["001"]), None, [str(d / "v.pdf"), str(d / "v.csv")])
    out = pd.read_csv(d / "v.csv", dtype={"gene": str})
    assert (d / "v.pdf").stat().st_size > 0
    assert dict(zip(out["gene"], out["status"])) == {"1": "up", "002": "down", "004": "ns"}, out
