PURPOSE <- "Clustered heatmap of selected or top-variance features across samples"
INPUTS <- "1: CSV/TSV matrix, first column feature id, one column per sample"
OUTPUTS <- "1: figure (format from extension); optional 2: plot table CSV of the plotted values in plotted order"
PLOT_TABLE_OUTPUT <- 2L
LIMITATIONS <- "Row z-scores and average-linkage Euclidean clustering on the plotted values; no statistical feature selection"
PARAMS <- list(features = list(), n_top_var = 50L, log1p = FALSE, zscore = TRUE, cluster_rows = TRUE, cluster_cols = TRUE,
               exclude = list(), title = "", font_size = 8, width = 6, height = 6)

run <- function(inputs, params, seeds, outputs) {
  p <- params
  m <- as.matrix(utils::read.delim(inputs[[1L]], sep = if (grepl("\\.(tsv|txt)$", inputs[[1L]])) "\t" else ",", row.names = 1L, check.names = FALSE))
  m <- m[, !colnames(m) %in% unlist(p$exclude), drop = FALSE]
  if (isTRUE(p$log1p)) m <- log1p(m)
  if (length(p$features)) m <- m[intersect(unlist(p$features), rownames(m)), , drop = FALSE] else {
    v <- apply(m, 1L, stats::var); m <- m[order(-v, seq_along(v))[seq_len(min(p$n_top_var, nrow(m)))], , drop = FALSE]
  }
  if (isTRUE(p$zscore)) { s <- apply(m, 1L, stats::sd); s[s == 0] <- 1; m <- (m - rowMeans(m)) / s }
  if (isTRUE(p$cluster_rows) && nrow(m) > 2L) m <- m[stats::hclust(stats::dist(m), "average")$order, , drop = FALSE]
  if (isTRUE(p$cluster_cols) && ncol(m) > 2L) m <- m[, stats::hclust(stats::dist(t(m)), "average")$order, drop = FALSE]
  plot <- BioDataLedger::bdl_pl_heatmap(m, if (isTRUE(p$zscore)) "row z-score" else "value", row_order = rownames(m),
                                        column_order = colnames(m), title = if (nzchar(p$title)) p$title else NULL) +
    ggplot2::theme(text = ggplot2::element_text(size = p$font_size), axis.text.x = ggplot2::element_text(angle = 90, hjust = 1))
  ggplot2::ggsave(outputs[[1L]], plot, width = p$width, height = p$height)
  if (length(outputs) > 1L) utils::write.csv(m, outputs[[2L]])
}

test <- function(directory) {
  utils::write.csv(data.frame(gene = c("g1", "g2", "g3", "g4"), S1 = c(1, 9, 1, 5), S2 = c(9, 1, 9, 5), S3 = c(1, 9, 2, 5),
                              S4 = c(9, 1, 8, 5)), file.path(directory, "m.csv"), row.names = FALSE)
  out <- file.path(directory, c("h.pdf", "h.csv"))
  run(list(file.path(directory, "m.csv")), {set <- list(features = list("g1", "g2", "g3", "missing")); replace(PARAMS, names(set), set)}, NULL, as.list(out))
  table <- utils::read.csv(out[[2L]], row.names = 1L)
  stopifnot(identical(sort(rownames(table)), c("g1", "g2", "g3")), abs(mean(unlist(table["g1", ]))) < 1e-9,
            abs(match("S1", names(table)) - match("S3", names(table))) == 1L)
}
