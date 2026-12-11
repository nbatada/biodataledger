local({
  library(BioDataLedger)
  root <- normalizePath(tempfile('lookup-'), mustWork = FALSE); dir.create(root); root <- normalizePath(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('sample,PC1', 'S1,1'), file.path(root, 'cohortB_counts.csv'))
  writeLines("pca <- function(inputs, params, seeds, outputs) writeLines('x', outputs[[1]])", file.path(root, 'pca.R'))
  p <- ProjectBundle$create('Lookup', root)
  b <- p$register_data('cohortB_counts.csv', 'counts', hash = TRUE)
  p$set_current(b, 'pca', 'agreed input')
  ana <- p$register_analysis('PCA', list(b), code = 'pca.R', method = 'prcomp', params = list(cohort = 'B', n_pcs = 10L))
  receipt <- p$run_analysis(ana, 'pca', list(list(path = 'pca_B.png', kind = 'figure', type = 'pca')))
  p$save()
  brief <- p$find()
  stopifnot(identical(brief$current[[1]]$ref, 'DATA-001@1'), identical(brief$current[[1]]$file, 'unchanged'),
            identical(brief$current[[1]]$current_for, list('pca')), length(brief$changed) == 0L)
  item <- p$find('PCA for cohort B', 1L)$items[[1]]
  stopifnot(identical(item$kind, 'figure'), identical(item$entry_point, 'pca'), identical(item$params$cohort, 'B'),
            identical(item$inputs[[1]]$ref, 'DATA-001@1'), identical(item$code[[1]]$file, 'match'),
            identical(unlist(item$hits), c('b', 'cohort', 'pca')))
  writeLines(c('sample,PC1', 'S1,1', 'S2,2'), file.path(root, 'cohortB_counts.csv'))
  brief <- p$find()
  stopifnot(identical(brief$changed[[1]]$file, 'changed'), identical(brief$current[[1]]$file, 'changed'))
  stopifnot(inherits(tryCatch(p$find('pca', 21L), error = identity), 'error'))
})
