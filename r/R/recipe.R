.recipe_same <- function(a, b) !is.null(a) && !is.null(b) &&
  identical(a$project_id, b$project_id) && identical(a$id, b$id) && a$revision == b$revision

.recipe_next_path <- function(path, taken) {
  base <- basename(path)
  ext <- regmatches(base, regexpr("\\.[^.]*$", base))
  if (!length(ext)) ext <- ""
  stem <- sub("-r[0-9]+$", "", substr(base, 1L, nchar(base) - nchar(ext)))
  n <- 2L
  repeat {
    candidate <- file.path(dirname(path), paste0(stem, "-r", n, ext))
    if (!file.exists(candidate) && !candidate %in% taken) return(candidate)
    n <- n + 1L
  }
}

bdl_recipe <- function(project, ref) {
  fig <- project$get_figure(ref)
  receipt <- if (is.null(fig$analysis)) list(status = "unknown") else project$get_execution(fig$analysis)
  if (identical(receipt$status, "started"))
    receipt <- tryCatch(project$get_execution(utils::modifyList(fig$analysis, list(revision = 2L))), error = function(e) receipt)
  template <- if (identical(receipt$status, "unknown")) NULL else project$get_analysis(receipt$template_ref)
  produced <- any(vapply(receipt$outputs, function(x) .recipe_same(x$record_ref, fig$ref), logical(1)))
  reason <- if (identical(receipt$status, "unknown")) "figure was not produced by run_analysis" else
    if (!identical(receipt$status, "succeeded")) paste("run status is", receipt$status) else
    if (!produced) "figure is not a registered output of its run" else
    if (!is.null(template$details$execution_receipt)) "run used another run as its template; rerun from the original template" else
    if (!length(receipt$params)) "template records no params to change" else NULL
  out <- list(figure_ref = fig$ref, figure_path = fig$path, rerunnable = is.null(reason), reason = reason,
              method = fig$method, params = fig$params, code = fig$code)
  if (identical(receipt$status, "unknown")) return(out)
  inputs <- lapply(receipt$inputs, function(x) project$get_data(ref = x$ref))
  out$language <- receipt$language; out$entry_point <- receipt$entry_point
  out$template_ref <- receipt$template_ref; out$run_ref <- receipt$run_ref; out["seeds"] <- list(receipt$seeds)
  out$code <- list(path = receipt$code$path, snapshot = fig$code_availability[[1L]]$path, sha256 = receipt$code$digest)
  out$inputs <- lapply(inputs, function(x) list(ref = x$ref, name = x$name, path = x$path))
  out$outputs <- lapply(receipt$outputs, function(x) {
    output <- list(kind = x$kind, type = x$type, record_ref = x$record_ref,
      path = if (is.null(x$record_ref)) x$path else (if (identical(x$kind, "figure")) project$get_figure(x$record_ref) else project$get_data(ref = x$record_ref))$path)
    c(output, x[intersect(c("figure_sources", "rendering_output"), names(x))])
  })
  out$upstream_not_rerun <- Filter(Negate(is.null), lapply(inputs, function(x) x$scope$transformation_ref))
  ancestry <- template$details$figure_rerun
  if (.is_obj(ancestry) && isTRUE(ancestry$parent_in_receipt)) {
    position <- which(vapply(receipt$outputs, function(x) .recipe_same(x$record_ref, fig$ref), logical(1)))
    parents <- receipt$rerun_output_parents
    parent <- if (length(position) == 1L && position <= length(parents)) parents[[position]]
    ancestry <- if (!is.null(parent)) list(of = parent, set = ancestry$set)
  }
  out["rerun_of"] <- list(ancestry)
  out$object_checks_required <- any(vapply(receipt$input_checkpoints$checks, function(x) length(x$objects) > 0L, logical(1)))
  if (out$object_checks_required) {
    out$object_check_specs <- receipt$object_check_specs
    if (is.null(receipt$object_check_specs)) {
      out$object_check_refs <- lapply(receipt$input_checkpoints$checks[[1L]]$objects, function(x) x$ref)
    }
  }
  out
}

.recipe_require_object_checks <- function(project, info, object_checks) {
  if (!info$object_checks_required) return(invisible(NULL))
  needed <- info$object_check_specs
  selectors_recorded <- !is.null(needed)
  if (!selectors_recorded) needed <- lapply(info$object_check_refs, function(ref) list(ref = ref))
  available <- lapply(object_checks, function(spec) {
    if (!.is_obj(spec) || !is.function(spec$get_object)) return(NULL)
    spec$ref <- project$get_data(ref = spec$ref)$ref
    spec
  })
  for (expected in needed) {
    matches <- which(vapply(available, function(spec) {
      .recipe_same(spec$ref, expected$ref) && (!selectors_recorded ||
        identical(spec$assay, expected$assay) && identical(spec$layer, expected$layer))
    }, logical(1)))
    if (!length(matches)) .fail("OBJECT_CHECKS_REQUIRED: supply the original object checks")
    available <- available[-matches[[1L]]]
  }
}

.recipe_revise_template <- function(project, ref, params, rerun, reason) {
  template <- project$get_analysis(ref)
  details <- template$details
  details$figure_rerun <- rerun
  if (is.null(details[[.metadata_binding_key]]))
    return(project$update_record(ref, list(params = params, details = details), reason))
  if (any(c(.analysis_protocol_key, .comparison_keys) %in% names(details)))
    .fail("Protected analysis requires its dedicated writer")
  # The recipe changes parameters and ancestry while preserving the exact metadata bindings.
  handle <- environment(project$update_record)
  revised <- .copy(.record(handle$state, ref))
  latest <- get(revised$id, attr(handle$state, "record_index")$latest)
  revised$revision <- handle$state$records[[latest]]$revision + 1L
  revised$created_at <- .now()
  revised$params <- params
  revised$details$figure_rerun <- rerun
  new_ref <- handle$append_record(revised, "update_record", context_check = FALSE)
  handle$state$history[[length(handle$state$history)]]$reason <- reason
  new_ref
}

bdl_rerun_figure <- function(project, ref, set, object_checks = list()) {
  info <- bdl_recipe(project, ref)
  if (!info$rerunnable) stop("RECIPE_NOT_RERUNNABLE: ", info$reason, call. = FALSE)
  .recipe_require_object_checks(project, info, object_checks)
  if (!is.list(set) || !length(set) || is.null(names(set)) || any(!nzchar(names(set))))
    stop("set must be a nonempty named list of recorded params", call. = FALSE)
  unknown <- sort(setdiff(names(set), names(info$params)))
  if (length(unknown)) stop("PARAM_NOT_EXPOSED: ", paste(unknown, collapse = ", "), "; recorded params: ",
                            paste(sort(names(info$params)), collapse = ", "), "; edit the recipe code instead", call. = FALSE)
  taken <- character()
  specs <- lapply(info$outputs, function(x) {
    taken <<- c(taken, .recipe_next_path(x$path, taken))
    if (!is.null(x$figure_sources)) x$figure_sources$asset_id <- NULL
    fields <- if (identical(x$kind, "figure")) intersect(c("type", "figure_sources", "rendering_output"), names(x))
    c(list(path = taken[[length(taken)]], kind = x$kind), x[fields])
  })
  params <- info$params
  params[names(set)] <- set
  label <- paste0(info$figure_ref$id, "@", info$figure_ref$revision)
  parents <- lapply(info$outputs, function(x) if (identical(x$kind, "figure")) x$record_ref)
  ancestry <- list(of = info$figure_ref, set = set, parent_in_receipt = TRUE)
  template_ref <- .recipe_revise_template(project, info$template_ref, params, ancestry,
    paste("rerun", label, "with", jsonlite::toJSON(set[order(names(set))], auto_unbox = TRUE)))
  capture <- environment(project$run_analysis)$run_analysis_capture
  receipt <- capture(template_ref, info$entry_point, specs, info$seeds, verify_inputs = TRUE,
                     verify_code = FALSE, object_checks = object_checks, rerun_output_parents = parents)
  index <- which(vapply(info$outputs, function(x) .recipe_same(x$record_ref, info$figure_ref), logical(1)))[[1L]]
  list(figure_ref = receipt$outputs[[index]]$record_ref, path = receipt$outputs[[index]]$path, previous_ref = info$figure_ref,
       set = set, template_ref = template_ref, receipt_ref = receipt$receipt_ref,
       outputs = lapply(receipt$outputs, function(x) list(kind = x$kind, path = x$path, record_ref = x$record_ref)),
       upstream_not_rerun = info$upstream_not_rerun)
}
