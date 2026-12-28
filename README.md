# JobPilot

JobPilot is a small Python command-line tool that searches the Bundesagentur
für Arbeit (BA) job board for Werkstudent and entry-level full-time roles,
compares each available job description with a configurable candidate profile,
and writes a German Markdown report. It is an explainable keyword heuristic,
not an AI model or an automated application system.

## Features

- Searches the BA's official Jobsuche API; it does not scrape job-board pages.
- Filters by location, distance, publication window, role type, and profile
  keywords before requesting job details.
- Shows the keywords and profile evidence behind each recommended match.
- Remembers processed job reference numbers to mark new results and optionally
  suppress previously seen results.
- Runs offline tests with mocked API responses.

## Architecture

| Path | Responsibility |
| --- | --- |
| `job_agent.py` | Script entry point |
| `job_agent/cli.py` | Arguments, search orchestration, filtering, and report output |
| `job_agent/api.py` | BA API client, request pacing, retries, and reference encoding |
| `job_agent/scoring.py` | Profile loading, title screening, and match scoring |
| `job_agent/state.py` | Local JSON state for previously seen job references |
| `job_agent/report.py` | German Markdown report rendering |
| `job_agent/candidate_profile.json` | Search terms, title filters, and weighted requirements |
| `tests/test_job_agent.py` | Network-free unit and pipeline tests |
| `.github/workflows/job-agent.yml` | Scheduled and manually triggered report generation |

## Requirements and installation

Python 3.10 or newer is recommended. Install the small runtime/test dependency
set in an isolated environment:

```bash
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Configuration

Edit `job_agent/candidate_profile.json` to configure:

- Search queries for Werkstudent and full-time roles.
- Positive and negative title keywords used by the inexpensive pre-screen.
- Requirement checks, their JD keywords, evidence text, coverage, weights, and
  the minimum number of domain checks needed for a meaningful score.

The profile is personal configuration. Review it and generated reports before
publishing them; the report includes profile summary fields and the workflow
commits reports and duplicate-detection state to the repository.

## Security and privacy

The previous README reported that MQTT broker credentials had been committed
historically. The available checkout is shallow, so that history and any later
rotation could not be independently verified during this review. Treat those
credentials as compromised and rotate them in the broker console; this update
does not rewrite Git history. The MQTT script currently contains placeholders,
not usable credentials.

Keep API keys and other credentials out of source, reports, and logs. The job
profile and generated reports contain candidate information; use a private
repository or sanitize those files before publishing them.

The API client sends the public key used by the BA Jobsuche web application by
default. If BA changes that key, set `JOBSUCHE_API_KEY` in the environment:

```bash
export JOBSUCHE_API_KEY="your-current-key"
```

Do not commit a replacement key. The API key is sent in the `X-API-Key` HTTP
header. The client uses a timeout, request pacing, and retries for network
errors, HTTP 429, and server-side errors.

## Usage

From the repository root:

```bash
python job_agent.py
python job_agent.py --mode werkstudent --wo München --umkreis 25 --days 14
python job_agent.py --mode both --keywords "Python" "Machine Learning"
python job_agent.py --only-new
python job_agent.py --min-match 70 --max-details 20 --out /tmp/jobs.md
python job_agent.py --help
```

By default, JobPilot searches Regensburg within 50 km for Werkstudent and
full-time roles published in the last 30 days. It writes a report to
`docs/job-search/ba-job-agent-<location>.md` and updates
`docs/job-search/.seen_jobs.json`. `--only-new` limits recommendations to job
references not previously processed; the state file is persisted between runs.
Use `--profile` and `--state-file` to select alternate local files.

## BA Jobsuche API

The client follows the community documentation for the official BA API:
[bundesAPI/jobsuche-api](https://github.com/bundesAPI/jobsuche-api). It calls
the `jobs` search endpoint under
`https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4`, passing
search terms, location, radius, role type, publication window, and pagination
parameters. It then requests `jobdetails/{refnr}` for shortlisted results.
Reference numbers are URL-safe Base64 encoded, as used by the BA web client.

Search results are paged and deduplicated by `refnr`. Detail requests are
limited by `--max-details` to reduce unnecessary API traffic. The API's
publication filter is also checked locally because older, edited listings may
still be returned. An unavailable API key produces an actionable
`JOBSUCHE_API_KEY` error; malformed or unavailable responses stop or reject
the affected work rather than being treated as valid job data.

## Matching algorithm

The score is a transparent, profile-driven keyword heuristic:

1. Positive/negative keywords screen job titles before the more expensive
   detail request. A negative title keyword alone rejects a role; a positive
   match keeps it.
2. For each configured requirement, the algorithm looks for any configured
   keyword in the job title, occupation, and description. Short terms (three
   characters or fewer) must match at word boundaries; longer terms may match
   inside German compound words.
3. Only requirements with at least one keyword hit are *active*. The displayed
   percentage is the weighted average of those active requirements, assigning
   full, half, or zero credit according to the profile's coverage value.
4. A percentage is not enough to recommend a role: a minimum number of active
   domain checks must also be met. Candidates must then meet `--min-match`.

This is not semantic matching: it does not understand context, negation,
synonyms, seniority beyond title filters, or whether a listed skill is truly
required. A high score can reflect only a subset of the profile. Treat every
percentage as approximate (`≈`) and read the original listing before applying.

## GitHub Actions

`.github/workflows/job-agent.yml` runs the mocked pytest suite before report
generation. On success, the scheduled workflow runs each Monday at 04:00 UTC;
`workflow_dispatch` also allows a location and role mode to be supplied
manually. The report job writes the Markdown report and seen-job state back to
the repository. It requires repository contents write access for that commit;
the test job needs read access only.

## Testing

The suite uses a fake HTTP session and makes no external API calls:

```bash
python -m pytest -q
```

## Limitations and future improvements

- Coverage is limited to jobs published through the BA Jobsuche API; roles
  listed only on employer sites or other job boards are not found.
- Keyword rules and candidate-provided coverage are manual and can produce
  false positives or false negatives. A reviewed synonym/negation model and
  evaluation set could improve matching without hiding its reasoning.
- The workflow commits generated reports and state. A private repository or a
  sanitized profile is preferable when report content should not be public.
- The public API key, response schema, and service availability may change.
- Further work could add schema-focused fixtures for real API responses,
  report retention, and an opt-in local-only profile/report mode.
