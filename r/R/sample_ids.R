# Read-only comparison of explicitly supplied sample or library identifiers.
.sample_id_side <- function(values) {
  if (is.null(values)) return(list(values = NULL, duplicates = character(), invalid = integer()))
  if (!is.character(values) || !is.null(dim(values))) return(list(values = NULL, duplicates = character(), invalid = 0L))
  invalid <- which(is.na(values) | !nzchar(values) | grepl('^[ \\t\\r\\n]|[ \\t\\r\\n]$', values, perl = TRUE))
  if (length(invalid)) return(list(values = NULL, duplicates = character(), invalid = as.integer(invalid)))
  list(values = unname(values), duplicates = unique(values[duplicated(values)]), invalid = integer())
}

.compare_sample_ids <- function(expected_ids, observed_ids) {
  expected <- .sample_id_side(expected_ids); observed <- .sample_id_side(observed_ids)
  report <- .obj(status = 'UNKNOWN', expected_count = if (is.null(expected$values)) NULL else length(expected$values),
    observed_count = if (is.null(observed$values)) NULL else length(observed$values),
    missing_ids = NULL, extra_ids = NULL, missing_count = NULL, extra_count = NULL,
    duplicate_expected_ids = .arr(as.list(expected$duplicates)), duplicate_observed_ids = .arr(as.list(observed$duplicates)),
    invalid_expected_positions = .arr(as.list(expected$invalid)), invalid_observed_positions = .arr(as.list(observed$invalid)),
    unknown = list(), claim_scope = 'Explicit identifier-list comparison only; not scientific validity or approval.')
  if (is.null(expected_ids)) report$unknown <- c(report$unknown, list('expected_ids_absent'))
  if (is.null(observed_ids)) report$unknown <- c(report$unknown, list('observed_ids_absent'))
  if (length(report$unknown)) return(report)
  if (length(expected$invalid) || length(observed$invalid) || length(expected$duplicates) || length(observed$duplicates)) {
    report$status <- 'INVALID'; return(report)
  }
  report$missing_ids <- .arr(as.list(expected$values[!(expected$values %in% observed$values)]))
  report$extra_ids <- .arr(as.list(observed$values[!(observed$values %in% expected$values)]))
  report$missing_count <- length(report$missing_ids); report$extra_count <- length(report$extra_ids)
  report$status <- if (!length(report$missing_ids) && !length(report$extra_ids)) 'MATCH' else 'MISMATCH'
  report
}
