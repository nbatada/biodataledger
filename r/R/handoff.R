# Read-only inspection of two exact retained DATA records.
.handoff_exact <- function(value) {
  if (is.character(value) && length(value) == 1L && !grepl('@', value, fixed = TRUE))
    .fail('EXACT_REF: input_ref and output_ref require ID@revision')
}
.handoff_checked <- function(state, resolve_data, selected_ref) {
  item <- .obj(ref = NULL, status = 'verification_error', path = NULL, observed_sha256 = NULL, verification_error = NULL)
  record <- tryCatch(.record(state, selected_ref), error = function(e) e)
  if (inherits(record, 'error') || !identical(record$kind, 'data')) {
    item$verification_error <- if (inherits(record, 'error')) conditionMessage(record) else 'wrong record kind'
    return(list(item = item, record = NULL))
  }
  item$ref <- .make_ref(state, record)
  verified <- tryCatch(resolve_data(ref = item$ref, verify = 'sha256'), error = function(e) e)
  if (inherits(verified, 'error')) {
    item$verification_error <- conditionMessage(verified)
    return(list(item = item, record = record))
  }
  item$status <- 'verified'; item$path <- verified$path
  item$observed_sha256 <- verified$verification$observed_sha256
  list(item = item, record = record)
}
.handoff_execution <- function(state, get_execution, producer, output_ref) {
  unknown <- function(reason, start_status = 'unknown', start_authenticity = NULL) .obj(scope = 'exact_producer_revision', status = 'unknown', reason = reason,
                                    relationship = 'not_recorded', receipt_ref = NULL, run_ref = NULL,
                                    start_status = start_status, start_authenticity = start_authenticity,
                                    input_consumption = 'unknown', scientific_validity = 'unknown', authenticity = NULL)
  if (is.null(producer)) return(unknown('producer_unknown'))
  start <- tryCatch(get_execution(producer), error = function(e) e)
  if (inherits(start, 'error')) return(unknown(conditionMessage(start)))
  if (producer$revision != 1L) return(unknown('terminal_receipt_not_recorded', start$status, start$authenticity))
  terminal <- tryCatch(.record(state, .obj(project_id = producer$project_id, id = producer$id, revision = 2L)), error = function(e) NULL)
  if (is.null(terminal) || !identical(terminal$kind, 'analysis')) return(unknown('terminal_receipt_not_recorded', start$status, start$authenticity))
  receipt <- tryCatch(get_execution(.make_ref(state, terminal)), error = function(e) e)
  if (inherits(receipt, 'error')) return(unknown(conditionMessage(receipt), start$status, start$authenticity))
  bound <- .result_equal(receipt$run_ref, producer) && any(vapply(receipt$outputs, function(item)
    identical(item$status, 'registered') && .result_equal(item$record_ref, output_ref), logical(1)))
  if (identical(receipt$status, 'unknown') || !bound) return(unknown('terminal_receipt_not_bound_to_exact_output', start$status, start$authenticity))
  .obj(scope = 'exact_producer_revision', status = receipt$status, reason = receipt$error,
       relationship = 'registered_output', receipt_ref = receipt$receipt_ref, run_ref = receipt$run_ref,
       start_status = start$status, start_authenticity = start$authenticity,
       input_consumption = if (is.null(receipt$input_consumption)) 'unknown' else receipt$input_consumption,
       scientific_validity = if (is.null(receipt$scientific_validity)) 'unknown' else receipt$scientific_validity,
       authenticity = receipt$authenticity)
}
.inspect_handoff <- function(state, dirty, input_ref, output_ref, resolve_data, get_execution) {
  .handoff_exact(input_ref); .handoff_exact(output_ref)
  input <- .handoff_checked(state, resolve_data, input_ref)
  selected_output <- tryCatch(.record(state, output_ref), error = function(e) NULL)
  if (!is.null(input$record) && !is.null(selected_output) && identical(.make_ref(state, input$record), .make_ref(state, selected_output)))
    output <- list(item = .copy(input$item), record = input$record)
  else output <- .handoff_checked(state, resolve_data, output_ref)
  producer <- if (is.null(output$record)) NULL else output$record$scope$transformation_ref
  producer_record <- if (is.null(producer)) NULL else tryCatch(.record(state, producer), error = function(e) NULL)
  if (is.null(producer_record) || !identical(producer_record$kind, 'analysis')) producer <- NULL
  linkage <- if (is.null(producer_record) || is.null(producer_record$inputs) || is.null(input$item$ref)) 'unknown' else
    if (any(vapply(producer_record$inputs, function(ref) .result_equal(ref, input$item$ref), logical(1)))) 'listed' else 'not_listed'
  .obj(next_task = .copy(state$project$next_task), registry_revision = state$state_revision, unsaved = dirty,
       input = input$item, output = output$item,
       producer = .obj(status = if (is.null(producer)) 'unknown' else 'declared', ref = .copy(producer),
                       name = if (is.null(producer_record)) NULL else producer_record$name),
       input_linkage = .obj(scope = 'declared_producer_inputs', status = linkage,
                            qualification = 'declared_link_only_not_input_consumption'),
       execution_evidence = .handoff_execution(state, get_execution, producer, output$item$ref))
}
