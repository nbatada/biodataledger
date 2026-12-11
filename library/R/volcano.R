PURPOSE <- "Volcano plot from a differential-expression table"
INPUTS <- "1: CSV/TSV with one row per feature, a log2 fold-change column and an adjusted p-value column"
OUTPUTS <- "1: figure (format from extension); optional 2: plot table CSV with a status column (up, down, ns)"
PLOT_TABLE_OUTPUT <- 2L
LIMITATIONS <- "Plots supplied statistics only; never tests or adjusts p-values. Thresholds are inclusive"
PARAMS <- list(logfc_col = "log2FoldChange", p_col = "padj", label_col = "", contrast = "", logfc_cutoff = 1,
               p_cutoff = 0.05, zero_p_floor = NULL, top_labels = 10L, exclude = list(), font_size = 10,
               width = 5, height = 4)

run <- function(inputs, params, seeds, outputs) {
  p <- params
  sep <- if (grepl("\\.(tsv|txt)$", inputs[[1L]])) "\t" else ","
  label <- if (nzchar(p$label_col)) p$label_col else names(utils::read.delim(inputs[[1L]], sep = sep, check.names = FALSE, nrows = 1L))[[1L]]
  table <- utils::read.delim(inputs[[1L]], sep = sep, check.names = FALSE, colClasses = stats::setNames("character", label))
  table <- table[!as.character(table[[label]]) %in% unlist(p$exclude) & !is.na(table[[p$logfc_col]]) & !is.na(table[[p$p_col]]), , drop = FALSE]
  fc <- table[[p$logfc_col]]; hit <- table[[p$p_col]] <= p$p_cutoff
  table$status <- ifelse(hit & fc >= p$logfc_cutoff, "up", ifelse(hit & fc <= -p$logfc_cutoff, "down", "ns"))
  plot <- BioDataLedger::bdl_pl_volcano(table, p$logfc_col, p$p_col, if (nzchar(p$contrast)) p$contrast else p$logfc_col,
                                        p$logfc_cutoff, p$p_cutoff, zero_p_floor = p$zero_p_floor, feature = label)
  top <- utils::head(table[table$status != "ns", , drop = FALSE][order(table[table$status != "ns", p$p_col]), , drop = FALSE], p$top_labels)
  if (nrow(top)) {
    top$y <- -log10(ifelse(top[[p$p_col]] == 0, p$zero_p_floor, top[[p$p_col]]))
    plot <- plot + ggplot2::geom_text(data = data.frame(log2fc = top[[p$logfc_col]], neglog10_padj = top$y, label = top[[label]]),
                                      ggplot2::aes(x = .data$log2fc, y = .data$neglog10_padj, label = .data$label), colour = "black", vjust = -0.5,
                                      size = p$font_size * 0.25, inherit.aes = FALSE)
  }
  plot <- plot + ggplot2::theme(text = ggplot2::element_text(size = p$font_size))
  ggplot2::ggsave(outputs[[1L]], plot, width = p$width, height = p$height)
  if (length(outputs) > 1L) utils::write.csv(table, outputs[[2L]], row.names = FALSE)
}

test <- function(directory) {
  utils::write.csv(data.frame(gene = c("001", "002", "003", "004", "005"), log2FoldChange = c(3, -2.5, 0.2, 4, 1.5),
                              padj = c(1e-10, 1e-4, 1e-6, 0.2, NA)), file.path(directory, "de.csv"), row.names = FALSE)
  out <- file.path(directory, c("v.pdf", "v.csv"))
  run(list(file.path(directory, "de.csv")), replace(PARAMS, "exclude", list(list("003"))), NULL, as.list(out))
  table <- utils::read.csv(out[[2L]], colClasses = c(gene = "character"))
  stopifnot(file.size(out[[1L]]) > 0, identical(setNames(table$status, table$gene), c(`001` = "up", `002` = "down", `004` = "ns")))
}
