local({
  library(BioDataLedger)
  root <- tempfile('checkpoint-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('sample,value', 'S1,1'), file.path(root, 'input.csv'))
  project <- ProjectBundle$create('Synthetic checkpoint', root)
  project$register_data('input.csv', 'input', hash = TRUE)
  first <- project$checkpoint('load counts', list(table = data.frame(a = 1:3), n = 3L), next_task = 'Normalize', refs = list('DATA-001@1'))
  second <- project$checkpoint('normalize', list(table = data.frame(a = 1:3), scaled = 0.5))
  stopifnot(identical(first$objects[[1L]]$ref, second$objects[[1L]]$ref), !project$status()$unsaved,
            identical(ProjectBundle$open(root)$resume()$next_task, 'Normalize\nRefs: DATA-001@1'))
  restored <- new.env()
  stopifnot(identical(ProjectBundle$open(root)$restore(restored), c('table', 'n', 'scaled')),
            identical(restored$table, data.frame(a = 1:3)), identical(restored$scaled, 0.5))
  project$checkpoint('recount', list(n = 4L))
  project$update_record(first$objects[[2L]]$ref, list(name = 'renamed'), 'metadata correction'); project$save()
  ProjectBundle$open(root)$restore(restored)
  stopifnot(identical(restored$n, 4L))
  cat('x', file = second$objects[[2L]]$path, append = TRUE)
  stopifnot(inherits(tryCatch(ProjectBundle$open(root)$restore(new.env()), error = identity), 'error'),
            inherits(tryCatch(project$checkpoint('bad', list(1)), error = identity), 'error'))
})
