library(BioDataLedger)

main <- function() {
  root <- tempfile("recipe-"); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c("sample,value", "S1,1", "S2,2", "S3,3"), file.path(root, "table.csv"))
  writeLines(c(
    "run <- function(inputs, params, seeds, outputs) {",
    "  rows <- utils::read.csv(inputs[[1]])",
    "  rows <- rows[!rows$sample %in% unlist(params$exclude), ]",
    "  writeLines(jsonlite::toJSON(list(rows = rows$sample, params = params), auto_unbox = TRUE), outputs[[1]])",
    "}"), file.path(root, "plot.R"))
  p <- ProjectBundle$create("Recipe", root)
  prep <- p$register_analysis("Prepare table", list(), method = "normalize")
  table <- p$register_result("table.csv", prep, hash = TRUE)
  template <- p$register_analysis("Plot", list(table), code = "plot.R", method = "scatter",
                                  params = list(font_size = 10L, legend.position = "right", exclude = list()))
  fig <- p$run_analysis(template, "run", list(list(path = "fig.json", kind = "figure", type = "scatter",
    figure_sources = list(relationship = "declared", rendering_inputs = list(table)))))$outputs[[1]]$record_ref
  info <- bdl_recipe(p, fig)
  stopifnot(info$rerunnable, identical(info$language, "r"), identical(info$entry_point, "run"),
            file.exists(info$code$snapshot), length(info$upstream_not_rerun) == 1L,
            identical(info$upstream_not_rerun[[1]]$id, prep$id))
  writeLines("stop('edited source must not run')", file.path(root, "plot.R"))
  out <- bdl_rerun_figure(p, fig, list(legend.position = "bottom", exclude = list("S2")))
  written <- jsonlite::fromJSON(out$path, simplifyVector = FALSE)
  stopifnot(identical(basename(out$path), "fig-r2.json"), identical(unlist(written$rows), c("S1", "S3")),
            identical(written$params$legend.position, "bottom"), written$params$font_size == 10L,
            !identical(out$figure_ref$id, fig$id))
  again <- bdl_recipe(ProjectBundle$open(root), out$figure_ref)
  stopifnot(identical(again$rerun_of$of$id, fig$id), again$template_ref$revision == 2L)
  stopifnot(identical(ProjectBundle$open(root)$get_figure(out$figure_ref)$rendering_inputs, list(table)))
  third <- bdl_rerun_figure(p, out$figure_ref, list(font_size = 14L))
  stopifnot(identical(basename(third$path), "fig-r3.json"),
            identical(jsonlite::fromJSON(third$path)$params$legend.position, "bottom"))
  refused <- tryCatch(bdl_rerun_figure(p, fig, list(colour = "red")), error = conditionMessage)
  stopifnot(startsWith(refused, "PARAM_NOT_EXPOSED: colour"))
  writeLines("<svg/>", file.path(root, "manual.svg"))
  manual <- p$register_figure("manual.svg", "scatter", analysis = template)
  stopifnot(!bdl_recipe(p, manual)$rerunnable)
  writeLines("run <- function(inputs, params, seeds, outputs) for (x in outputs) writeLines('x', x)", file.path(root, "two.R"))
  two <- p$register_analysis("Two", list(), code = "two.R", params = list(size = 1L))
  made <- p$run_analysis(two, "run", list(list(path = "two.svg", kind = "figure", type = "x"), list(path = "two-r2.svg", kind = "figure", type = "x")))
  siblings <- bdl_rerun_figure(p, made$outputs[[1]]$record_ref, list(size = 2L))
  paths <- vapply(siblings$outputs, function(x) basename(x$path), character(1))
  stopifnot(identical(paths, c("two-r3.svg", "two-r4.svg")))
  reopened <- ProjectBundle$open(root)
  stopifnot(all(vapply(seq_along(siblings$outputs), function(i)
    identical(bdl_recipe(reopened, siblings$outputs[[i]]$record_ref)$rerun_of$of,
              made$outputs[[i]]$record_ref), logical(1))))
  direct <- p$run_analysis(siblings$template_ref, "run", list(list(path = "other.svg", kind = "figure", type = "x")))
  stopifnot(is.null(bdl_recipe(p, direct$outputs[[1L]]$record_ref)$rerun_of))
  writeLines("run <- function(inputs, params, seeds, outputs) for (i in 1:2) writeLines('x', outputs[[i]])",
             file.path(root, "sibling.R"))
  sibling <- p$register_analysis("Sibling", list(), code = "sibling.R", params = list(size = 1L))
  partial <- tryCatch(p$run_analysis(sibling, "run", list(
    list(path = "partial.svg", kind = "figure", type = "x", rendering_output = 2L),
    list(path = "partial.csv", kind = "result"), list(path = "missing.csv", kind = "result"))),
    BioDataLedgerExecutionError = function(e) e$receipt)
  stopifnot(identical(partial$status, "incomplete"), identical(partial$outputs[[2L]]$status, "registered"),
            is.null(p$get_figure(partial$outputs[[1L]]$record_ref)$rendering_inputs))
  writeLines("run <- function(inputs, params, seeds, outputs) {writeLines('x', outputs[[1]]); stop('halt')}", file.path(root, "half.R"))
  half <- p$register_analysis("Half", list(), code = "half.R", params = list(size = 1L))
  failed <- tryCatch(p$run_analysis(half, "run", list(list(path = "half.svg", kind = "figure", type = "x"), list(path = "half.csv", kind = "result"))), BioDataLedgerExecutionError = function(e) e$receipt)
  chained <- p$run_analysis(p$get_execution(utils::modifyList(p$get_figure(fig)$analysis, list(revision = 2L)))$receipt_ref, "run", list(list(path = "again.json", kind = "figure", type = "scatter")), verify_code = FALSE)
  stopifnot(grepl("original template", bdl_recipe(p, chained$outputs[[1]]$record_ref)$reason))
  writeLines(c("sample_id", "S1"), file.path(root, "meta.csv"))
  meta <- p$register_metadata("meta.csv", "sample_preparation", "sample_id", authority = "lab", reason = "fixture")
  bound <- p$bind_metadata(p$register_analysis("Bound", list(), code = "two.R", params = list(size = 1L)), list(meta), "attach samples")
  bound_fig <- p$run_analysis(bound, "run", list(list(path = "bound.txt", kind = "figure", type = "x")))$outputs[[1]]$record_ref
  rerun <- bdl_rerun_figure(p, bound_fig, list(size = 2L))
  reopened <- ProjectBundle$open(root)
  info <- bdl_recipe(reopened, rerun$figure_ref)
  stopifnot(identical(info$rerun_of$of, bound_fig),
            identical(reopened$get_analysis(info$template_ref)$details$bl_metadata_bindings,
                      reopened$get_analysis(bound)$details$bl_metadata_bindings))
  stopifnot(identical(bdl_recipe(p, failed$outputs[[1]]$record_ref)$reason, "run status is failed"))
}

main()
