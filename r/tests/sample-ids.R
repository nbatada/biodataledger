local({
  library(BioDataLedger)
  root <- tempfile('sample-ids-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  project <- ProjectBundle$create('synthetic sample IDs', root)
  registry <- file.path(root, '.nb_project_bundle', 'project.json')
  before <- readBin(registry, 'raw', n = file.info(registry)$size)
  report <- project$compare_sample_ids(c('S1', 'S2', 'S3'), c('S2', 'S4'))
  stopifnot(identical(report$status, 'MISMATCH'), identical(report$missing_ids, list('S1', 'S3')),
            identical(report$extra_ids, list('S4')), report$missing_count == 2L, report$extra_count == 1L,
            identical(before, readBin(registry, 'raw', n = file.info(registry)$size)), !project$status()$unsaved)
  empty <- project$compare_sample_ids(character(), character())
  stopifnot(identical(empty$status, 'MATCH'), empty$expected_count == 0L, empty$observed_count == 0L)
  stopifnot(identical(project$compare_sample_ids(c('S2', 'S1'), c('S1', 'S2'))$status, 'MATCH'))
  substitution <- project$compare_sample_ids(c('S1', 'S2'), c('S1', 'S3'))
  stopifnot(identical(substitution$missing_ids, list('S2')), identical(substitution$extra_ids, list('S3')),
            identical(project$compare_sample_ids('Sample 01', 'Sample 01')$status, 'MATCH'))
  absent <- project$compare_sample_ids(NULL, character())
  stopifnot(identical(absent$status, 'UNKNOWN'), identical(absent$unknown, list('expected_ids_absent')))
  duplicate <- project$compare_sample_ids(c('S1', 'S1'), 'S1')
  stopifnot(identical(duplicate$status, 'INVALID'), identical(duplicate$duplicate_expected_ids, list('S1')),
            is.null(duplicate$missing_ids), is.null(duplicate$missing_count))
  invalid <- project$compare_sample_ids(c('S1', ' '), 'S1')
  stopifnot(identical(invalid$status, 'INVALID'), identical(invalid$invalid_expected_positions, list(2L)), is.null(invalid$missing_ids))
})
