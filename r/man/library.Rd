\name{bdl_scripts}
\alias{bdl_scripts}
\alias{bdl_run_script}
\alias{bdl_publish_script}
\alias{bdl_outdated_scripts}
\title{List, Run, Publish and Audit Versioned Library Scripts}
\description{
A script library is a ledger of tested, versioned scripts for routine plots and
analyses. List its scripts, run one on project data with changed params, publish
a new version, or find figures made with an older version.
}
\usage{
bdl_scripts(library = NULL, language = NULL)
bdl_run_script(project, name, inputs, params = list(), outputs = NULL, seeds = NULL, library = NULL)
bdl_publish_script(path, note, library = NULL)
bdl_outdated_scripts(project, library = NULL)
}
\arguments{
\item{library}{Library directory. Defaults to the \code{BDL_SCRIPT_LIBRARY} environment variable.}
\item{language}{\code{"R"} or \code{"Python"} to list one language only.}
\item{project}{An opened \code{ProjectBundle}.}
\item{name}{Script name, or \code{name@VERSION} to pin a version.}
\item{inputs}{List of exact data refs or current purposes.}
\item{params}{Named list of listed params to change.}
\item{outputs}{Output descriptors for \code{run_analysis}. Defaults to \code{name.pdf}.}
\item{seeds}{Seeds passed to \code{run_analysis}.}
\item{path}{Script file defining \code{PURPOSE}, \code{INPUTS}, \code{OUTPUTS},
\code{LIMITATIONS}, \code{PARAMS}, \code{run} and \code{test}.}
\item{note}{What changed and why.}
}
\value{
\code{bdl_scripts} returns one entry per script with name, version, language,
purpose, inputs, outputs, params and last change. \code{bdl_run_script} returns
the \code{run_analysis} receipt. \code{bdl_publish_script} returns name, version,
language and note. \code{bdl_outdated_scripts} returns the scripts used at an older
version, with the figures they made.
}
\details{
\code{bdl_run_script} adopts the library version with \code{register_helper_from},
saves the project, registers an analysis with all params and \code{helper_refs},
and runs the retained snapshot through \code{run_analysis}. Unknown params fail with
\code{PARAM_NOT_EXPOSED}. \code{bdl_publish_script} runs the script's \code{test}
first and fails with \code{TEST_FAILED} without publishing.
}
\examples{
\dontrun{
p <- ProjectBundle$open("/absolute/project")
bdl_scripts("~/git/lib/bdl_scripts", "R")
bdl_run_script(p, "volcano", list("DATA-003@1"), list(p_cutoff = 0.01), library = "~/git/lib/bdl_scripts")
}
}
