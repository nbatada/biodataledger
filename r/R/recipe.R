.recipe_same <- function(a, b) !is.null(a) && !is.null(b) && identical(a$id, b$id) && a$revision == b$revision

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
    if (!is.null(template$details$bl_metadata_bindings)) "template has metadata bindings, which update_record cannot revise in R" else
    if (!length(receipt$params)) "template records no params to change" else NULL
  out <- list(figure_ref = fig$ref, figure_path = fig$path, rerunnable = is.null(reason), reason = reason,
              method = fig$method, params = fig$params, code = fig$code)
  if (identical(receipt$status, "unknown")) return(out)
  inputs <- lapply(receipt$inputs, function(x) project$get_data(ref = x$ref))
  out$language <- receipt$language; out$entry_point <- receipt$entry_point
  out$template_ref <- receipt$template_ref; out$run_ref <- receipt$run_ref; out["seeds"] <- list(receipt$seeds)
  out$code <- list(path = receipt$code$path, snapshot = fig$code_availability[[1L]]$path, sha256 = receipt$code$digest)
  out$inputs <- lapply(inputs, function(x) list(ref = x$ref, name = x$name, path = x$path))
  out$outputs <- lapply(receipt$outputs, function(x) list(kind = x$kind, type = x$type, record_ref = x$record_ref,
    path = if (is.null(x$record_ref)) x$path else (if (identical(x$kind, "figure")) project$get_figure(x$record_ref) else project$get_data(ref = x$record_ref))$path))
  out$upstream_not_rerun <- Filter(Negate(is.null), lapply(inputs, function(x) x$scope$transformation_ref))
  out["rerun_of"] <- list(template$details$figure_rerun)
  out$object_checks_required <- any(vapply(receipt$input_checkpoints$checks, function(x) length(x$objects) > 0L, logical(1)))
  out
}

bdl_rerun_figure <- function(project, ref, set, object_checks = list()) {
  info <- bdl_recipe(project, ref)
  if (!info$rerunnable) stop("RECIPE_NOT_RERUNNABLE: ", info$reason, call. = FALSE)
  if (info$object_checks_required && !length(object_checks))
    stop("OBJECT_CHECKS_REQUIRED: the original run checked live objects; pass object_checks as for run_analysis", call. = FALSE)
  if (!is.list(set) || !length(set) || is.null(names(set)) || any(!nzchar(names(set))))
    stop("set must be a nonempty named list of recorded params", call. = FALSE)
  unknown <- sort(setdiff(names(set), names(info$params)))
  if (length(unknown)) stop("PARAM_NOT_EXPOSED: ", paste(unknown, collapse = ", "), "; recorded params: ",
                            paste(sort(names(info$params)), collapse = ", "), "; edit the recipe code instead", call. = FALSE)
  details <- project$get_analysis(info$template_ref)$details
  details$figure_rerun <- list(of = info$figure_ref, set = set)
  params <- info$params
  params[names(set)] <- set
  label <- paste0(info$figure_ref$id, "@", info$figure_ref$revision)
  template_ref <- project$update_record(info$template_ref, list(params = params, details = details),
    paste("rerun", label, "with", jsonlite::toJSON(set[order(names(set))], auto_unbox = TRUE)))
  taken <- character()
  specs <- lapply(info$outputs, function(x) {
    taken <<- c(taken, .recipe_next_path(x$path, taken))
    c(list(path = taken[[length(taken)]], kind = x$kind), if (identical(x$kind, "figure")) list(type = x$type))
  })
  receipt <- project$run_analysis(template_ref, info$entry_point, specs, info$seeds, verify_code = FALSE, object_checks = object_checks)
  index <- which(vapply(info$outputs, function(x) .recipe_same(x$record_ref, info$figure_ref), logical(1)))[[1L]]
  list(figure_ref = receipt$outputs[[index]]$record_ref, path = receipt$outputs[[index]]$path, previous_ref = info$figure_ref,
       set = set, template_ref = template_ref, receipt_ref = receipt$receipt_ref,
       outputs = lapply(receipt$outputs, function(x) list(kind = x$kind, path = x$path, record_ref = x$record_ref)),
       upstream_not_rerun = info$upstream_not_rerun)
}
