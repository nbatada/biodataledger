library(BioDataLedger)

main <- function() {
  scripts <- normalizePath(file.path(commandArgs(TRUE)[[1L]], "library", "R"), mustWork = TRUE)
  for (path in list.files(scripts, "\\.R$", full.names = TRUE)) {
    env <- new.env(parent = globalenv()); sys.source(path, envir = env)
    work <- tempfile("script-test-"); dir.create(work); env$test(work); unlink(work, recursive = TRUE)
  }
  base <- tempfile("script-library-"); dir.create(base); on.exit(unlink(base, recursive = TRUE), add = TRUE)
  lib <- file.path(base, "lib"); root <- file.path(base, "project"); dir.create(lib); dir.create(root)
  writeLines(c("gene,log2FoldChange,padj", "A,3,1e-10", "B,-2.5,1e-4", "C,0.2,1e-6", "D,4,0.2"), file.path(root, "de.csv"))
  p <- ProjectBundle$create("Analysis", root)
  de <- p$register_data("de.csv", "result", hash = TRUE); p$set_current(de, "de_table", "DE table for plotting"); p$save()
  stopifnot(bdl_publish_script(file.path(scripts, "volcano.R"), "initial", lib)$version == 1L)
  entry <- bdl_scripts(lib)[[1L]]
  stopifnot(identical(entry$name, "volcano"), identical(entry$language, "R"), identical(entry$params$p_col, "padj"))
  old <- setwd(root); on.exit(setwd(old), add = TRUE)
  receipt <- bdl_run_script(p, "volcano", list("de_table"), list(logfc_cutoff = 2),
                            list(list(path = "v.pdf", kind = "figure", type = "volcano"), list(path = "v.csv", kind = "result")), library = lib)
  stopifnot(identical(receipt$status, "succeeded"), file.exists(file.path(root, "v.pdf")))
  run <- p$get_analysis(receipt$receipt_ref)
  stopifnot(run$params$logfc_cutoff == 2, identical(run$params$p_col, "padj"))
  helper <- p$get_helper(run$details$bl_helper_refs[[1L]])
  stopifnot(helper$foreign_refs[[1L]]$ref$revision == 1L)
  stopifnot(inherits(tryCatch(bdl_run_script(p, "volcano", list(de$ref), list(colour = "red"), library = lib), error = identity), "error"))
  broken <- file.path(base, "volcano.R")
  writeLines(sub("fc >= p$logfc_cutoff", "fc > 9", readLines(file.path(scripts, "volcano.R")), fixed = TRUE), broken)
  failed <- tryCatch(bdl_publish_script(broken, "flip", lib), error = conditionMessage)
  stopifnot(grepl("TEST_FAILED", failed), bdl_scripts(lib)[[1L]]$version == 1L)
  writeLines(sub("top_labels = 10L", "top_labels = 20L", readLines(file.path(scripts, "volcano.R")), fixed = TRUE), broken)
  stopifnot(bdl_publish_script(broken, "label more hits", lib)$version == 2L, identical(bdl_scripts(lib)[[1L]]$last_change, "label more hits"))
  stale <- bdl_outdated_scripts(p, lib)
  stopifnot(length(stale) == 1L, stale[[1L]]$used == 1L, stale[[1L]]$current == 2L,
            identical(stale[[1L]]$figures[[1L]], paste0(receipt$outputs[[1L]]$record_ref$id, "@1")))
  pinned <- bdl_run_script(p, "volcano@1", list("de_table"), outputs = list(list(path = "v1.pdf", kind = "figure", type = "volcano")), library = lib)
  stopifnot(p$get_analysis(pinned$receipt_ref)$params$top_labels == 10L)
  current <- bdl_run_script(p, "volcano", list("de_table"), outputs = list(list(path = "v2.pdf", kind = "figure", type = "volcano")), library = lib)
  stopifnot(p$get_analysis(current$receipt_ref)$params$top_labels == 20L)
  cat("script library R tests passed\n")
}

main()
