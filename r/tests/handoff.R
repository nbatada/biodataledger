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

local({
  library(BioDataLedger)
  root <- tempfile('resume-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('value', '1'), file.path(root, 'input.csv'))
  project <- ProjectBundle$create('Synthetic resume', root)
  empty <- project$resume()
  stopifnot(identical(empty$status, 'no_recorded_task'), is.null(empty$next_task), is.null(empty$purpose))
  project$set_context(list(next_task = ' \r\n\u00a0\t'))
  stopifnot(identical(project$resume()$status, 'no_recorded_task'))
  project$set_context(list(next_task = '\u180e'))
  stopifnot(identical(project$resume()$status, 'recorded_task'))
  input <- project$register_data('input.csv', 'input', hash = TRUE)
  latest <- project$update_record(input, list(name = 'revised'), 'synthetic correction')
  project$set_next_task('Inspect the original', list(input))
  stopifnot(project$resume()$unsaved)
  invisible(project$save())
  unlink(file.path(root, 'input.csv'))
  project <- ProjectBundle$open(root)
  registry <- file.path(root, '.nb_project_bundle', 'project.json')
  before <- readBin(registry, 'raw', n = file.size(registry))
  report <- project$resume()
  stopifnot(!report$unsaved, identical(report$next_task, 'Inspect the original\nRefs: DATA-001@1'),
            identical(report$citations_status, 'interpreted'), identical(report$citations[[1L]]$status, 'found'),
            identical(report$citations[[1L]]$ref, input), latest$revision == 2L)
  foreign <- input; foreign$project_id <- 'foreign'
  duplicate <- c(input, list(id = 'DATA-002'))
  invalid_utf8 <- rawToChar(as.raw(255)); Encoding(invalid_utf8) <- 'UTF-8'
  for (invalid in list(list('Task', list('DATA-001')), list('Task', list('DATA-001@99')),
                       list('Task', list(foreign)), list('Task', rep(list(input), 9L)),
                       list('Task', list(duplicate)), list(invalid_utf8, list()),
                       list('Task', list('DATA-001@9007199254740992')),
                       list('Task\rRefs: DATA-001@1', list(input)))) {
    stopped <- tryCatch(do.call(project$set_next_task, invalid), error = identity)
    stopifnot(inherits(stopped, 'error'), identical(project$resume(), report))
  }
  stopifnot(identical(readBin(registry, 'raw', n = file.size(registry)), before))
  for (task in c('Refs: DATA-001@1, foreign/DATA-001@1', 'Refs: DATA-001@1,',
                 'Refs: DATA-001@1\nRefs: DATA-001@2', 'Refs: DATA-001@9007199254740992')) {
    project$set_context(list(next_task = task))
    report <- project$resume()
    stopifnot(identical(report$next_task, task), identical(report$citations_status, 'uninterpreted'), !length(report$citations))
  }
  project$set_context(list(next_task = 'Inspect DATA-001@1'))
  stopifnot(identical(project$resume()$citations_status, 'absent'))
  task <- 'Inspect caf\u00e9 samples'
  Encoding(task) <- 'bytes'
  project$set_next_task(task)
  project$save()
  stopifnot(identical(ProjectBundle$open(root)$resume()$next_task, 'Inspect caf\u00e9 samples'))
})
