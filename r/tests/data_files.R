library(BioDataLedger)

expect_error <- function(expr, pattern) {
  error <- tryCatch(force(expr), error = identity)
  stopifnot(inherits(error, "error"), grepl(pattern, conditionMessage(error), fixed = TRUE))
}

local({
  root <- tempfile("data-files-"); dir.create(root); root <- normalizePath(root)
  external <- tempfile("external-"); writeLines("abc", external); external <- normalizePath(external)
  on.exit(unlink(c(root, external), recursive = TRUE), add = TRUE)
  write_file <- function(path, value = "abc") {
    file <- file.path(root, path)
    dir.create(dirname(file), recursive = TRUE, showWarnings = FALSE)
    writeLines(value, file)
    file
  }
  first <- write_file("a/source.csv")
  second <- write_file("b/source.csv")
  p <- ProjectBundle$create("file lookup and retry", root)
  a <- p$ensure_data("a/source.csv", "input", name = "display label", context = list(z = list(NULL, TRUE), a = 1L))
  b <- p$register_data(second, "table", hash = FALSE)
  third <- p$register_data(write_file("c/source.csv"), "other table")
  stopifnot(identical(p$ensure_data(first, "input", name = "display label", context = list(a = 1, z = list(NULL, TRUE))), a))
  expect_error(p$ensure_data(first, "input"), "declaration conflict")
  expect_error(p$ensure_data(first, "input", name = "display label", context = list(a = 1 + .Machine$double.eps, z = list(NULL, TRUE))), "declaration conflict")
  expect_error(p$ensure_data(first, "precision", value = 1 + .Machine$double.eps), "round-trip")
  expect_error(p$ensure_data(first, "input", hash = TRUE), "flags")
  expect_error(p$ensure_data(second, "table"), "MISSING_DIGEST")
  expect_error(p$ensure_data("/dev/null", "device"), "regular file")

  latest <- p$update_record(a, list(name = "renamed"), "correct label")
  retired <- p$update_record(b, list(status = "inactive"), "retire table")
  expect_error(p$ensure_data(second, "table"), "inactive")
  p$save()
  p <- ProjectBundle$open(root)
  p$ensure_data(first, "input", name = "renamed", context = list(a = 1, z = list(NULL, TRUE)))
  state_path <- file.path(root, ".nb_project_bundle", "project.json")
  before <- readLines(state_path, warn = FALSE)
  writeLines("xyz", first)
  expect_error(p$ensure_data(first, "input", name = "renamed", context = list(a = 1, z = list(NULL, TRUE))), "DIGEST_MISMATCH")
  unlink(first)
  direct <- p$find_data(path = "a/source.csv")
  stopifnot(identical(direct, p$find_data(path = first)), identical(direct$items[[1L]]$ref, latest),
            identical(direct$items[[1L]]$name, "renamed"))
  page <- p$find_data(filename = "source.csv", limit = 1L)
  stopifnot(page$total == 2L, page$next_offset == 1L, length(page$items) == 1L)
  stopifnot(identical(p$find_data(filename = "source.csv", limit = 1L, offset = page$next_offset)$items[[1L]]$ref, third))
  history <- p$find_data(filename = "source.csv", historical = TRUE)
  stopifnot(history$total == 5L, identical(history$items[[4L]]$ref, retired), p$find_data(filename = "display label")$total == 0)
  expect_error(p$find_data(), "exactly one")
  expect_error(p$find_data(filename = "a/source.csv"), "basename")
  expect_error(p$find_data(filename = "source.csv", historical = 1), "boolean")
  stopifnot(!p$status()$unsaved, identical(readLines(state_path, warn = FALSE), before))

  file <- write_file("new.csv")
  original <- p$ensure_data(file, "input")
  duplicate <- p$register_data(file, "input", hash = TRUE)
  expect_error(p$ensure_data(file, "input"), "ambiguous")
  p$update_record(duplicate, list(status = "inactive"), "resolve duplicate")
  stopifnot(identical(p$ensure_data(file, "input"), original))
  replacement <- write_file("replacement.csv")
  p$update_record(original, list(path = replacement), "move recorded locator")
  expect_error(p$ensure_data(file, "input"), "historical")
  unlink(file)
  stopifnot(file.symlink(replacement, file))
  expect_error(p$ensure_data(file, "input"), "symbolic-link")
  ext <- p$ensure_data(external, "external input")
  p$rebind_external(ext, replacement, "verified alternate host copy")
  expect_error(p$ensure_data(external, "external input"), "binding")
  expect_error(p$ensure_data(replacement, "external input"), "binding")

  growing <- write_file("growing.csv")
  calls <- 0L
  assign(".bdl_data_growth_hook", function(path) {
    if (identical(path, growing)) {
      calls <<- calls + 1L
      writeLines("longer payload", growing)
    }
  }, .GlobalEnv)
  ns <- asNamespace("BioDataLedger")
  trace(".hash", where = ns, print = FALSE, tracer = quote(.GlobalEnv$.bdl_data_growth_hook(path)))
  tryCatch(expect_error(p$ensure_data(growing, "input"), "FILE_CHANGED"), finally = {
    untrace(".hash", where = ns)
    rm(".bdl_data_growth_hook", envir = .GlobalEnv)
  })
  stopifnot(calls == 1L, p$find_data(path = growing, historical = TRUE)$total == 0)
})
