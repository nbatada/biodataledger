PURPOSE <- "Sample PCA scatter fitted from a feature-by-sample matrix"
INPUTS <- "1: CSV/TSV matrix, first column feature id, one column per sample; optional 2: sample table whose first column is the sample id"
OUTPUTS <- "1: figure (format from extension); optional 2: plot table CSV of sample coordinates and percent variance"
LIMITATIONS <- "Linear PCA on the top-variance features of the values given; no normalization beyond optional log1p and scaling"
PARAMS <- list(n_top_var = 500L, log1p = FALSE, scale = FALSE, pcs = list(1L, 2L), color_by = "", label = FALSE,
               exclude = list(), title = "", font_size = 10, point_size = 2, width = 5, height = 4)

run <- function(inputs, params, seeds, outputs) {
  p <- params
  read <- function(path) utils::read.delim(path, sep = if (grepl("\\.(tsv|txt)$", path)) "\t" else ",", row.names = 1L, check.names = FALSE)
  m <- as.matrix(read(inputs[[1L]])); m <- m[, !colnames(m) %in% unlist(p$exclude), drop = FALSE]
  if (isTRUE(p$log1p)) m <- log1p(m)
  v <- apply(m, 1L, stats::var); m <- m[order(-v, seq_along(v))[seq_len(min(p$n_top_var, nrow(m)))], , drop = FALSE]
  if (isTRUE(p$scale)) m <- m[apply(m, 1L, stats::var) > 0, , drop = FALSE]
  fit <- stats::prcomp(t(m), center = TRUE, scale. = isTRUE(p$scale))
  signs <- sign(fit$rotation[cbind(apply(abs(fit$rotation), 2L, which.max), seq_len(ncol(fit$rotation)))])
  scores <- sweep(fit$x, 2L, signs, `*`); variance <- 100 * fit$sdev^2 / sum(fit$sdev^2)
  a <- p$pcs[[1L]]; b <- p$pcs[[2L]]; xn <- paste0("PC", a); yn <- paste0("PC", b)
  table <- data.frame(sample = colnames(m), x = scores[, a], y = scores[, b]); names(table)[2:3] <- c(xn, yn)
  color <- NULL
  if (length(inputs) > 1L && nzchar(p$color_by)) { table[[p$color_by]] <- read(inputs[[2L]])[table$sample, p$color_by]; color <- p$color_by }
  plot <- BioDataLedger::bdl_pl_pca(table, xn, yn, color = color, variance_percent = round(variance[c(a, b)], 1),
                                    sample_id = "sample", label_samples = isTRUE(p$label), title = if (nzchar(p$title)) p$title else NULL) +
    ggplot2::theme(text = ggplot2::element_text(size = p$font_size))
  ggplot2::ggsave(outputs[[1L]], plot, width = p$width, height = p$height)
  if (length(outputs) > 1L) utils::write.csv(cbind(table, pct_var_x = variance[a], pct_var_y = variance[b]), outputs[[2L]], row.names = FALSE)
}

test <- function(directory) {
  utils::write.csv(data.frame(gene = c("g1", "g2", "g3"), S1 = c(1, 10, 5), S2 = c(2, 9, 5), S3 = c(9, 1, 5), S4 = c(10, 2, 5),
                              S5 = c(100, 100, 100)), file.path(directory, "m.csv"), row.names = FALSE)
  utils::write.csv(data.frame(sample = c("S1", "S2", "S3", "S4"), group = c("a", "a", "b", "b")), file.path(directory, "s.csv"), row.names = FALSE)
  out <- file.path(directory, c("p.pdf", "p.csv"))
  run(as.list(file.path(directory, c("m.csv", "s.csv"))), {set <- list(color_by = "group", exclude = list("S5"), scale = TRUE); replace(PARAMS, names(set), set)}, NULL, as.list(out))
  table <- utils::read.csv(out[[2L]])
  stopifnot(identical(table$sample, c("S1", "S2", "S3", "S4")), identical(table$group, c("a", "a", "b", "b")),
            table$pct_var_x[[1L]] > 95, length(unique(sign(table$PC1[1:2]))) == 1L, all(sign(table$PC1[3:4]) == -sign(table$PC1[[1L]])))
}
