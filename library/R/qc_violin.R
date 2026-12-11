PURPOSE <- "Violin plots of per-cell QC metrics grouped by sample, with optional threshold lines"
INPUTS <- "1: CSV/TSV with one row per cell (e.g. exported obs) holding the group column and metric columns"
OUTPUTS <- "1: figure (format from extension); optional 2: plot table CSV of per-group count, median and cells outside thresholds"
LIMITATIONS <- "Displays metrics as given; thresholds are drawn and counted, never applied to data"
PARAMS <- list(group_by = "sample_id", metrics = list("n_genes_by_counts", "total_counts", "pct_counts_mt"), log_scale = list(),
               thresholds = structure(list(), names = character()), exclude = list(), ncol = 3L, title = "", font_size = 8,
               width = 9, height = 3)

run <- function(inputs, params, seeds, outputs) {
  p <- params
  cells <- utils::read.delim(inputs[[1L]], sep = if (grepl("\\.(tsv|txt)$", inputs[[1L]])) "\t" else ",", check.names = FALSE,
                             colClasses = stats::setNames("character", p$group_by))
  cells <- cells[!cells[[p$group_by]] %in% unlist(p$exclude), , drop = FALSE]
  groups <- sort(unique(cells[[p$group_by]])); summary <- list()
  plots <- lapply(unlist(p$metrics), function(metric) {
    part <- cells[!is.na(cells[[metric]]), , drop = FALSE]
    plot <- BioDataLedger::bdl_pl_violin_qc(part, p$group_by, metric, metric, group_order = intersect(groups, part[[p$group_by]])) +
      ggplot2::theme(text = ggplot2::element_text(size = p$font_size), axis.text.x = ggplot2::element_text(angle = 90, hjust = 1))
    if (metric %in% unlist(p$log_scale)) plot <- plot + ggplot2::scale_y_log10()
    limits <- p$thresholds[[metric]]; low <- if (length(limits)) limits[[1L]] else NULL; high <- if (length(limits) > 1L) limits[[2L]] else NULL
    for (line in list(low, high)) if (!is.null(line)) plot <- plot + ggplot2::geom_hline(yintercept = line, colour = "red", linetype = 2)
    for (g in groups) {
      v <- part[[metric]][part[[p$group_by]] == g]
      summary[[length(summary) + 1L]] <<- data.frame(group = g, metric = metric, n = length(v), median = stats::median(v),
        outside = (if (is.null(low)) 0L else sum(v < low)) + (if (is.null(high)) 0L else sum(v > high)))
    }
    plot
  })
  figure <- BioDataLedger::bdl_pl_compose(plots, ncol = min(p$ncol, length(plots))) + patchwork::plot_annotation(title = p$title)
  ggplot2::ggsave(outputs[[1L]], figure, width = p$width, height = p$height * ceiling(length(plots) / p$ncol))
  if (length(outputs) > 1L) utils::write.csv(do.call(rbind, summary), outputs[[2L]], row.names = FALSE)
}

test <- function(directory) {
  utils::write.csv(data.frame(sample_id = rep(c("A", "B", "C"), c(4, 4, 2)), total_counts = c(100, 200, 300, 5000, 150, 250, 350, 450, 1, 1),
                              pct_counts_mt = c(NA, NA, NA, NA, 1, 2, 3, 4, 50, 50)), file.path(directory, "obs.csv"), row.names = FALSE)
  out <- file.path(directory, c("q.pdf", "q.csv"))
  set <- list(metrics = list("total_counts", "pct_counts_mt"), ncol = 2L, exclude = list("C"),
              thresholds = list(total_counts = list(150, 1000), pct_counts_mt = list(NULL, 20)))
  run(list(file.path(directory, "obs.csv")), replace(PARAMS, names(set), set), NULL, as.list(out))
  table <- utils::read.csv(out[[2L]]); key <- paste(table$group, table$metric)
  stopifnot(table$outside[key == "A total_counts"] == 2L, table$n[key == "A pct_counts_mt"] == 0L,
            table$median[key == "B total_counts"] == 300, !"C" %in% table$group)
}
