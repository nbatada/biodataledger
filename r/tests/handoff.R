local({
  library(BioDataLedger)
  root <- tempfile('handoff-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('sample,value', 'S1,1'), file.path(root, 'input.csv'))
  writeLines(c(
    "good <- function(inputs, params, seeds, outputs) writeLines(c('sample,value', 'S1,2'), outputs[[1]])",
    "partial <- function(inputs, params, seeds, outputs) { writeLines(c('sample,value', 'S1,3'), outputs[[1]]); stop('synthetic failure') }"), file.path(root, 'run.R'))
  project <- ProjectBundle$create('Synthetic handoff', root)
  input <- project$register_data('input.csv', 'input', hash = TRUE)
  analysis <- project$register_analysis('full producer name', list(input), code = 'run.R')
  project$set_context(list(next_task = paste0('Review retained table: ', paste(rep('x', 400L), collapse = ''))))
  receipt <- project$run_analysis(analysis, 'good', list(list(path = 'result.csv', kind = 'result')))
  output <- receipt$outputs[[1]]$record_ref
  report <- project$inspect_handoff(input, output)
  stopifnot(identical(report$input$status, 'verified'), identical(report$output$status, 'verified'),
            identical(report$producer$ref, receipt$run_ref), identical(report$producer$name, 'full producer name execution'),
            identical(report$input_linkage$status, 'listed'), identical(report$execution_evidence$status, 'succeeded'),
            identical(report$execution_evidence$relationship, 'registered_output'),
            identical(report$execution_evidence$input_consumption, 'unknown'), nchar(report$next_task) > 160L)
  partial <- tryCatch(project$run_analysis(analysis, 'partial', list(list(path = 'partial.csv', kind = 'result'))), BioDataLedgerExecutionError = identity)
  partial_output <- partial$receipt$outputs[[1]]$record_ref
  stopifnot(identical(project$inspect_handoff(input, partial_output)$execution_evidence$status, 'failed'))
  writeLines(c('sample,value', 'S2,4'), file.path(root, 'other.csv'))
  other <- project$register_data('other.csv', 'other', hash = TRUE)
  stopifnot(identical(project$inspect_handoff(other, output)$input_linkage$status, 'not_listed'))
  unversioned <- tryCatch(project$inspect_handoff('DATA-001', output), error = identity)
  stopifnot(inherits(unversioned, 'error'), grepl('EXACT_REF', conditionMessage(unversioned), fixed = TRUE))
})
