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
  stopifnot(identical(ProjectBundle$open(root)$restore(restored), c('table', 'scaled')),
            identical(restored$table, data.frame(a = 1:3)), identical(restored$scaled, 0.5),
            !exists('n', envir = restored, inherits = FALSE))
  project$checkpoint('recount', list(n = 4L))
  project$update_record(first$objects[[2L]]$ref, list(name = 'renamed'), 'metadata correction'); project$save()
  ProjectBundle$open(root)$restore(restored)
  stopifnot(identical(restored$n, 4L))
  kept <- project$checkpoint('keep', list(m = 1L))
  project$update_record(kept$objects[[1L]]$ref, list(status = 'inactive'), 'withdrawn')
  project$checkpoint('keep again', list(m = 1L)); project$save()
  ProjectBundle$open(root)$restore(restored)
  stopifnot(identical(restored$m, 1L))
  cat('x', file = second$objects[[2L]]$path, append = TRUE)
  stopifnot(inherits(tryCatch(ProjectBundle$open(root)$restore(new.env(), cumulative = TRUE), error = identity), 'error'),
            inherits(tryCatch(project$checkpoint('bad', list(1)), error = identity), 'error'))
})

local({
  library(BioDataLedger)
  root <- tempfile('checkpoint-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  project <- ProjectBundle$create('Synthetic checkpoint', root)
  project$save(next_task = 'Preserve this task')
  for (bad in list(list(next_task = ' '), list(next_task = 'new task', refs = list('DATA-999@1')),
                   list(refs = list('DATA-001@1')))) {
    invalid <- tryCatch(do.call(project$checkpoint, c(list('incomplete', list(unwanted = 9)), bad)), error = identity)
    stopifnot(inherits(invalid, 'error'), !project$status()$unsaved,
              identical(project$resume()$next_task, 'Preserve this task'))
  }
  unused <- new.env(parent = emptyenv())
  project$restore(unused, cumulative = TRUE)
  stopifnot(!exists('unwanted', unused, inherits = FALSE))
  saved <- project$checkpoint('fit', list(counts = 'new', fit = 4))
  dest <- new.env(parent = emptyenv())
  dest$counts <- 'old'
  lockBinding('counts', dest)
  blocked <- tryCatch(ProjectBundle$open(root)$restore(dest), error = identity)
  stopifnot(inherits(blocked, 'error'), identical(dest$counts, 'old'), !exists('fit', dest, inherits = FALSE))
  unlockBinding('counts', dest)
  project$checkpoint('replace counts', list(counts = 'replacement'))
  moved <- paste0(root, '-copied')
  on.exit(unlink(moved, recursive = TRUE), add = TRUE)
  stopifnot(file.rename(root, moved))
  reopened <- ProjectBundle$open(moved)
  stopifnot(identical(reopened$restore(dest), 'counts'), identical(dest$counts, 'replacement'),
            !exists('fit', dest, inherits = FALSE))
  original <- new.env(parent = emptyenv())
  stopifnot(identical(reopened$restore(original, checkpoint_id = saved$checkpoint_id), c('counts', 'fit')),
            identical(original$counts, 'new'), identical(original$fit, 4))
  unlink(file.path(moved, 'results', 'objects', basename(saved$objects[[2L]]$path)))
  missing <- tryCatch(reopened$restore(dest, checkpoint_id = saved$checkpoint_id), error = identity)
  stopifnot(inherits(missing, 'error'), identical(dest$counts, 'replacement'), !exists('fit', dest, inherits = FALSE))
})
