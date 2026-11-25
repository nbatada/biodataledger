local({
  library(BioDataLedger)
  root <- tempfile('named-output-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('sample,value', 'S1,1'), file.path(root, 'result.csv'))
  writeLines(c('sample,value', 'S2,2'), file.path(root, 'other.csv'))
  project <- ProjectBundle$create('Synthetic named output', root)
  source <- project$register_data('result.csv', 'input', hash = TRUE)
  analysis <- project$register_analysis('synthetic producer', list(source))
  result <- project$register_result('result.csv', analysis, hash = TRUE)
  result <- project$set_presentation(result, 'ticket-018', 'shared-higher', '2026-11-24', reason = 'Synthetic output label')
  report <- project$resolve_named_output('ticket-018', 'shared-higher')
  stopifnot(identical(report$ref, result), identical(report$producer_ref, analysis), identical(report$producer_name, 'synthetic producer'),
            identical(report$producer_status, 'declared'), nchar(report$observed_sha256) == 64L)
  for (index in seq_len(101L)) {
    decoy <- project$register_data('other.csv', 'saved', hash = TRUE)
    project$set_presentation(decoy, 'ticket-018', paste0('shared-higher-', index), '2026-11-24', reason = 'Synthetic decoy')
  }
  stopifnot(identical(project$resolve_named_output('ticket-018', 'shared-higher')$ref, result))
  writeLines(c('sample,value', 'S1,2'), file.path(root, 'result.csv'))
  stale <- tryCatch(project$resolve_named_output('ticket-018', 'shared-higher'), error = function(e) e)
  stopifnot(inherits(stale, 'error'), grepl('DIGEST_MISMATCH', conditionMessage(stale), fixed = TRUE))
  writeLines(c('sample,value', 'S1,1'), file.path(root, 'result.csv'))
  other <- project$register_data('other.csv', 'saved', hash = TRUE)
  other <- project$set_presentation(other, 'ticket-018', 'shared-higher', '2026-11-24', reason = 'Synthetic output label')
  fails <- function(expr, pattern) {
    caught <- tryCatch(force(expr), error = function(e) e)
    inherits(caught, 'error') && grepl(pattern, conditionMessage(caught), fixed = TRUE)
  }
  stopifnot(fails(project$resolve_named_output('ticket-018', 'shared-higher'), 'AMBIGUOUS'))
  project$update_record(result, list(status = 'inactive'), 'Synthetic retirement')
  project$update_record(other, list(status = 'inactive'), 'Synthetic retirement')
  stopifnot(fails(project$resolve_named_output('ticket-018', 'shared-higher'), 'NO_MATCH'))
  project$register_data('result.csv', 'saved', hash = TRUE,
                        'biodataledger.presentation' = list(primary_topic = 'ticket-018', description = 'malformed-output'))
  stopifnot(fails(project$resolve_named_output('ticket-018', 'malformed-output'), 'NO_MATCH'))
})
