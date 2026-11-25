library(BioDataLedger)
main <- function() {
  root <- tempfile('persistence-'); dir.create(root)
  on.exit(unlink(root, recursive=TRUE), add=TRUE)
  writeLines('synthetic', file.path(root, 'data.csv'))
  p <- ProjectBundle$create('Persistence receipt', root)
  stale <- ProjectBundle$open(root)
  path <- file.path(root, '.nb_project_bundle', 'project.json')
  bytes <- function() readBin(path, 'raw', n=file.info(path)$size)
  initial <- bytes()
  d <- p$register_data('data.csv', 'input')
  p$set_current(d, 'analysis', 'synthetic choice')
  options(BioDataLedger.inject_save_before_rename=TRUE)
  on.exit(options(BioDataLedger.inject_save_before_rename=NULL), add=TRUE)
  failure <- tryCatch(p$save_and_confirm(next_task='Keep pending task', refs=list(d)), error=identity)
  options(BioDataLedger.inject_save_before_rename=NULL)
  stopifnot(inherits(failure, 'error'), p$status()$unsaved, identical(initial, bytes()),
            identical(p$resume()$next_task, 'Keep pending task\nRefs: DATA-001@1'))
  receipt <- p$save_and_confirm()
  state <- jsonlite::fromJSON(path, simplifyVector=FALSE)
  stopifnot(receipt$status == 'persisted', receipt$scope == 'all_pending_changes',
            receipt$registry_written, receipt$committed_revision == state$state_revision,
            receipt$previous_committed_revision + 1L == receipt$committed_revision,
            receipt$transaction_id == state$last_transaction, !p$status()$unsaved,
            identical(ProjectBundle$open(root)$resume()$citations[[1L]]$ref, d))
  events <- Filter(function(event) event$action == 'set_context', state$history)
  stopifnot(length(events) == 1L, events[[1L]]$transaction == receipt$transaction_id)
  before <- bytes()
  namespace <- asNamespace('BioDataLedger')
  trace('.hash', where=namespace, tracer=quote(stop('clean save performed I/O')), print=FALSE)
  traced <- TRUE
  on.exit(if (traced) untrace('.hash', where=namespace), add=TRUE)
  clean <- p$save_and_confirm()
  repeated <- p$save_and_confirm(next_task='Keep pending task', refs=list(d))
  stopifnot(clean$status == 'no_changes', !clean$registry_written,
            clean$committed_revision == clean$previous_committed_revision,
            identical(before, bytes()), identical(clean, repeated))
  untrace('.hash', where=namespace)
  traced <- FALSE
  failure <- tryCatch(stale$save_and_confirm(next_task='pending stale update'), error=identity)
  stopifnot(inherits(failure, 'error'), grepl('Stale project state', conditionMessage(failure), fixed=TRUE),
            stale$status()$unsaved, identical(stale$resume()$next_task, 'pending stale update'), identical(before, bytes()))
  p$set_context(list(purpose='Pending purpose'))
  for (save in list(p$save, p$save_and_confirm)) {
    failure <- tryCatch(save(refs=list(d)), error=identity)
    stopifnot(inherits(failure, 'error'), grepl('refs require next_task', conditionMessage(failure), fixed=TRUE),
              identical(before, bytes()), p$status()$unsaved)
    failure <- tryCatch(save(next_task='Inspect input', refs=list('DATA-001')), error=identity)
    stopifnot(inherits(failure, 'error'), identical(before, bytes()), p$status()$unsaved,
              identical(p$resume()$next_task, 'Keep pending task\nRefs: DATA-001@1'))
  }
  p$save(next_task='Updated task')
  reopened <- ProjectBundle$open(root)$resume()
  stopifnot(identical(reopened$next_task, 'Updated task'), identical(reopened$purpose, 'Pending purpose'))
}
main()
