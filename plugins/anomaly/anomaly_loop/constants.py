"""Every fixed number, name and vocabulary of the loop, in one place.

Change a value here, never at the place that uses it.
"""
import json
import re
from importlib.resources import files as resource_files
from pathlib import Path

# ---------- thresholds and windows ----------

NUDGE_MIN_SCORE = 4                  # nudge: open problems with at least this score
DIGEST_TOP = 3                       # digest backlog section: this many top problems, and this many top wins
REPEAT_MIN_SIGHTINGS = 3             # repeated action: seen this many times ...
REPEAT_MIN_SESSIONS = 2              # ... in at least this many sessions ...
REPEAT_WINDOW_DAYS = 14              # ... within this many days
CHURN_MIN_COMMITS = 3                # needs-rework: this many commits ...
CHURN_WINDOW_DAYS = 28               # ... within this many days
REWORK_MIN_OPEN_PROBLEMS = 3         # needs-rework: or this many open or reopened problems about one target
CHURN_GRACE_DAYS = 14                # targets created or rewritten this recently are exempt
STALE_DAYS = 21                      # one-sighting problems quiet for longer are offered as stale (ADR-0032)
UNUSED_DAYS = 56                     # a plugin skill unused this long is proposed for removal
TREND_WINDOW_DAYS = 14               # digest trends: last window against the one before
EXPERIMENT_CHECK_SESSIONS = 20       # default check: this many sessions of the relevant kind ...
EXPERIMENT_CHECK_DAYS = 21           # ... or this many days
BASELINE_DAYS = 28                   # experiment baseline before the fix
ACTIVE_GAP_SECONDS = 5 * 60          # a gap longer than this between entries is idle time
ELAPSED_GAP_MINUTES = 30             # a unit's elapsed minutes leave out a gap longer than this with no build line open
PROMPT_CACHE_DAYS = 30               # prompt excerpts older than this are pruned
USAGE_DAYS = 7                       # calibrate usage: the list-price dollars of this many days, today included
USAGE_PCT_RANGE = (1, 100)           # calibrate usage --pct: the /usage plan percentage, both ends included
USAGE_MEDIAN_MIN_LINES = 4           # calibrate usage: the median dollars per plan percent from this many usage lines on
METRICS_LOCK_WAIT_SECONDS = 30       # a measure run waits this long for METRICS_LOCK_FILE before it skips
METRICS_LOCK_STALE_SECONDS = 600     # a METRICS_LOCK_FILE older than this is taken over
# Price of one weighted token by model family relative to sonnet (= 1), from the API list prices
# (platform.claude.com/docs/en/about-claude/pricing.md, read 2026-10-10); a call's family is the word
# found in its model id. Only haiku has a long-prompt tier: a call whose prompt (input + cache writes
# + cache reads) is over LONG_PROMPT_TOKENS counts at LONG_PROMPT_FACTORS instead. Re-read the prices before
# changing a value; a model with no family here has no factor and is never guessed.
_PRICES_DATA = json.loads(resource_files(__package__).joinpath('data', 'prices.json').read_text(encoding='utf-8'))
MODEL_FACTORS = _PRICES_DATA['model_factors']
LONG_PROMPT_TOKENS = _PRICES_DATA['long_prompt_tokens']
LONG_PROMPT_FACTORS = _PRICES_DATA['long_prompt_factors']
# List prices in USD per million tokens, one row per model, in the order of PRICE_PARTS, read PRICES_DATE from
# platform.claude.com/docs/en/about-claude/pricing. A call's row is the one whose `<family>-<major>-<minor>` key
# is in its model id, not followed by another digit; a call over LONG_PROMPT_TOKENS of prompt takes its
# LONG_PROMPT_PRICES row when there is one. Re-read the prices before changing a value; a model with no row
# adds no dollars and is never guessed.
PRICES_DATE = _PRICES_DATA['prices_date']
PRICE_PARTS = tuple(_PRICES_DATA['price_parts'])
PRICES = {key: tuple(row) for key, row in _PRICES_DATA['prices'].items()}
LONG_PROMPT_PRICES = {key: tuple(row) for key, row in _PRICES_DATA['long_prompt_prices'].items()}

# ---------- vocabularies ----------

DEFAULT_TICKET_KEY = r'[A-Z][A-Z0-9]+-\d+'
KINDS = ('problem', 'win')
ENVIRONMENT_CATEGORIES = ('navigation', 'automated-checks', 'coding-standards', 'steering-files',
                          'tool-economy', 'no-ops', 'information-access')   # capture pass 1: the agent's environment
WORKFLOW_CATEGORIES = ('rework', 'late-catch', 'handoff-loss', 'manual-step', 'blocked',
                       'pipeline-fit')                                      # capture pass 2: the way of working
CATEGORIES = ENVIRONMENT_CATEGORIES + WORKFLOW_CATEGORIES
ACTIVE_STATUSES = ('open', 'reopened')
STATUSES = ACTIVE_STATUSES + ('fixed', 'wontfix', 'stale')   # stale: written by `calibrate close --stale` (ADR-0032)
IMPACT_RANGE = (1, 3)
EFFORTS = ('S', 'M', 'L')
EXPERIMENT_RESULTS = ('keep', 'revert', 'inconclusive', 'unproven')
VERDICTS = ('adopt', 'trial', 'park', 'reject')
SESSION_KINDS = ('build', 'plan', 'loop', 'research', 'config', 'debug', 'unknown')
BUILD_SKILLS = ()   # no default: the profile key build_skills names the skills that make a session 'build'
PROOF_KINDS = ('behaviour', 'look', 'measure', 'docs')   # the tag an AC line may carry (ADR-0029); untagged is behaviour; ticket_lines.py unpacks this order

# ---------- file names: home (durable) ----------

METRICS_FILE = 'metrics.jsonl'
METRICS_LOCK_FILE = 'metrics.lock'   # held by a measure run while it reads and writes METRICS_FILE (ADR-0026)
INDEX_FILE = 'INDEX.md'
ANOMALIES_DIR = 'anomalies'
IDEAS_DIR = 'ideas'
ADDENDA_DIR = 'addenda'              # <home>/addenda/<skill>.md and <home>/addenda/agents/<agent>.md (ADR-0023)
ADDENDA_MAX_LINES = 5                # lines in one addenda file: one line is one experiment
LENSES_FILE = 'lenses.jsonl'
SESSION_KINDS_FILE = 'session-kinds.jsonl'
PROFILE_FILE = 'profile.md'
WORK_UNITS_FILE = 'work-units.jsonl'   # one line per pipeline stage run: {feature, stage, session, date, ended}
                                        # plus started, doc_bytes, ticket and mode when they apply
USAGE_FILE = 'usage.jsonl'   # one {date, usd_7d, usage_pct} line per `calibrate usage --pct`
BACKFILL_STATUS_FILE = 'backfill-status.json'   # one {rebuilt, failed, seen, failure, uncommitted, applied, since, unshown} object (unshown: the rebuilt records the start message has not shown yet), rewritten by `backfill` only when it changes
BENCH_RUNS_FILE = 'bench-runs.jsonl'   # one row per `bench run` run of one set
PLUGIN_CODE = ('skills', 'hosts', 'anomaly_loop')   # the plugin folders whose commits since an experiment's `commit` verify counts
WORKLOG_BUILD_STAGE = 'build'   # the stage whose line, written after the merge, marks a ticket as merged
WORKLOG_REVIEW_STAGE = 'review'   # the one stage whose line may carry a review mode
WORKLOG_TICKET_STAGES = (WORKLOG_BUILD_STAGE, WORKLOG_REVIEW_STAGE)   # the stages whose line, and start, may name one ticket (--ticket)
REVIEW_MODES = ('ticket', 'delta', 'cumulative', 'combined', 'rules', 'spec', 'tickets')   # the review modes of AC-45, and the plan-gate modes

# ---------- file names: data folder (throwaway) ----------

STATE_FILE = 'measure-state.json'
NUDGE_MARKER_FILE = 'nudge-week'
BENCH_STALE_MARKER_FILE = 'bench-stale-week'
LAST_SEEN_VERSION_FILE = 'last-seen-version'
PROMPT_CACHE_FILE = Path('cache') / 'prompts.jsonl'
LENS_TALLY_FILE = 'lens-tally.jsonl'   # one {session, lens, accepted, rejected[, revised][, serious][, severity][, review][, call]} line per reviewer, its counts over its rounds; `review` names the review it belongs to (lens.review_mark); `call` is the id of the denied call a backfill rebuilt it from
LENS_BATCH_FILE = 'lens-batch-{session}.json'   # the observe batch `lens tally sum` writes for a session
WORKLOG_START_FILE = 'worklog-starts.jsonl'   # append-only: a {feature, stage, [ticket,] started} line per `worklog start`,
                                              # a {feature, stage, [ticket,] consumed} line when `worklog add` has read it

# ---------- observe: record limits ----------

SIGHTING_MAX_CHARS = 300             # one sighting: a short line in the writer's own words
PARAGRAPH_MAX_CHARS = 600            # an anomaly's problem or win paragraph, and its proposed fix
SIGHTING_SEPARATOR = ' · '           # sighting line: date, repository, session, what happened
IDENTIFIER_MAX_CHARS = 80            # a repository, session or lens name stored on a line of its own
SUMMARY_CHARS = 120                  # `observe list`: first words of an anomaly's text
COMMIT_SCOPE = 'anomaly'             # scope of the commit that records observe writes
UNKNOWN_REPO = 'unknown'             # repository name when the skill gives none

# ---------- digest trends ----------

DIGEST_TOP_SKILLS = 3                # digest trends: this many skills by weighted tokens
REVERTED_FIX_CHARS = 100             # digest trends: a reverted fix is cut to this many characters

# ---------- assess ----------

IDEA_QUOTE_MIN_WORDS = 4             # a quoted span of fewer words is a term, not a quote
IDEA_QUOTE_MAX_WORDS = 15            # an idea's body holds at most one quote, this many words at most
TEXT_KEY_PREFIX = 'text:'            # idea source for an assessed text or opinion: prefix + digest of its words
TEXT_KEY_LENGTH = 12                 # hex characters of that digest
ASSESS_DEFAULT_SCOPE = 'global'      # scope of an anomaly that `assess record` creates for an adopted idea
LINK_DIGEST_LENGTH = 8               # hex characters of the digest that stands for a link's query or routing fragment
LINK_TRACKING_PARAMS = ('fbclid', 'gclid', 'ref')   # query parameters that do not make a different page ...
LINK_TRACKING_PREFIXES = ('utm_',)                  # ... and the prefixes of such parameters

# ---------- digest flags and the nudge ----------

NEAR_DUPLICATE_MIN_OVERLAP = 0.6     # near-duplicates: signatures whose words overlap by at least this share
NEAR_DUPLICATE_MIN_TEXT_OVERLAP = 0.3  # near-duplicates: same target and category also needs this share of summary or fix words
REPEAT_MIN_PROMPT_WORDS = 3          # repeated prompts: shorter ones ("yes", "continue") are not counted
REPEAT_POINTER_MAX_WORDS = 8         # a repeated prompt this short fits a pointer, a longer one a skill
FLAGS_SHOW = 5                       # digest flag lists: this many lines per list, then "+n more"
CHURN_RUN_GAP_DAYS = 28              # needs-rework grace: a quiet spell longer than this ends a run of activity
PROMPT_SHOW_CHARS = 80               # repeated prompts are printed cut to this many characters
READ_ONLY_SHAPES = ('sed -n', 'grep', 'cat', 'head', 'tail', 'ls', 'git log', 'git show', 'git diff',
                    'git status')    # command shapes that only read: never offered for automation

# ---------- calibrate: experiments and verdicts ----------

FIXED_BY_SEPARATOR = SIGHTING_SEPARATOR   # fixed_by: the day the fix landed, then its commit or file
VERDICT_LEVEL = 0.10                 # verdict: a real change needs chance alone (two-way) at or below this share ...
VERDICT_MIN_CHANGE = 0.15            # ... a change by this share or more ...
VERDICT_MIN_SAMPLES = 5              # ... and this many sessions before the fix and since (and per digest trend window)
GUARD_LEVEL = 0.10                   # a guard is worse only when chance alone for a rise is at or below this share
PERMUTATION_SPLITS = 10_000          # chance alone: every split up to this many, else this many random ones ...
PERMUTATION_SEED = 9                 # ... drawn with this seed, so the same data always gives the same answer
VERDICT_RULE = 'permutation test, ADR-0009'   # the rule a verdict names in its reason
RARE_EVENT_RULE = 'rare-event rule, ADR-0009'   # ... and the rule of a rare-event primary (no count test)
SHARED_GUARD_RULE = 'shared-guard rule, ADR-0053'   # ... and of a worse guard shared with other experiments
SHARED_GUARD_NAMES = 2               # the shared-guard reason names this many peers, then counts the rest
WORKFLOW_MIN_SCORE = 4               # a workflow-category fix needs this score, unless impact is the highest
GUARD_MIN_SIGHTINGS = 2              # a sighting guard counts as worse only with this many sightings since the fix
QUALITY_GUARDS = ('rework sightings', 'late-catch sightings', 'interrupts')   # the only metrics a guard may be
ALARM_GUARDS = ('rework sightings', 'late-catch sightings')   # the guards the quality alarm watches (ADR-0054)
ALARM_DAYS = 7                       # quality alarm: the last window, read against the BASELINE_DAYS before it
ALARM_CANDIDATE_DAYS = 14            # quality alarm: an experiment with a fix day this recent is a candidate
ALARM_NAMES = 3                      # a firing alarm line names this many experiments, then counts the rest
GUARD_HELP = f'exactly one quality guard that must not get worse: {", ".join(QUALITY_GUARDS)}'

# ---------- ticket files ----------

TICKET_ADHOC_DIR = Path('.anomaly') / 'adhoc'   # a light-path ticket is one file here, under the main checkout
TICKET_SLUG_MAX_CHARS = 40           # adhoc ticket: the file name's slug made from the task text
TICKET_TITLE_MAX_CHARS = 80          # adhoc ticket: the heading is the task cut to this length
TICKET_FIELD_SEPARATOR = ' · '       # between the parts of a Result: or Red: line
TICKET_TIME_FORMAT = '%Y-%m-%d %H:%M'   # the times on a Metrics: line
TICKET_START_UNKNOWN = 'unknown'     # `started unknown` on a Metrics: line closed without a start time
KEY_LINE_CORE = 'Key'                # the ticket line that holds the key (the `key_line` port's core default)
GLOSSARY_FILE_CORE = 'CONTEXT.md'    # the glossary file when the profile's `glossary_file` is unset or a placeholder
TICKET_NUMBER_DIGITS = 2             # a ticket is named by a number of two ASCII digits (NN): ledger lines, work-unit lines
NO_START_WARNING = 'warning: no start time'   # printed (on stdout, like the other ticket warnings) by `worklog add` and `ticket result`
TICKET_STATUS_DONE = 'done'          # ticket Status: words the commands write or test for
TICKET_STATUS_IN_PROGRESS = 'in-progress'
TICKET_STATUS_READY = 'ready-for-agent'
TICKET_STATUS_UNKNOWN = 'unknown'    # what a ticket without a readable Status: line reports
TICKET_STATUS_HUMAN = 'ready-for-human'   # the other triage words of docs/formats.md
TICKET_STATUS_NEEDS_INFO = 'needs-info'
TICKET_STATUS_WONTFIX = 'wontfix'

# ---------- pipeline skills ----------

LOOP_SKILLS = ('measure', 'observe', 'calibrate', 'assess', 'findings')   # every other skill is a pipeline skill
PLAN_SKILLS = ('interview', 'specify', 'slice', 'explore')    # the skills that make a session 'plan' (ADR-0033)
RESEARCH_SKILLS = ('decide', 'research')                      # the skills that make a session 'research' (ADR-0041)
PLUGIN_AGENTS_DIR = 'agents'         # the plugin's agent files: <plugin folder>/agents/<agent>.md
SKILL_AGENTS = {                     # the agents each skill dispatches, whose addenda its first CLI call prints
    'review': ('code', 'feature', 'security', 'plan'),
    'conduct': ('facts', 'runner'),
    'interview': ('facts',),
    'diagnose': ('facts',),
    'architecture': ('facts',),
    'research': ('survey',),
    'decide': ('survey', 'stress'),
    'tests': ('survey',),
    'ship': ('docs',),
    'assess': ('digest',),
    'observe': ('digest',),
    'findings': ('label',),
}
SKILL_PORT_AGENTS = {                # the agents a skill dispatches through a port: port -> the agent of its core default,
    'build': {'implementer': 'implement', 'test_writer': 'test-writer'},   # whose addenda print only on that default
}
CLI_COMMAND = 'anomaly'   # the one way a skill runs the CLI
CLI_PATTERN = f'Bash({CLI_COMMAND} *)'   # the one entry of a pipeline skill's allowed-tools

# ---------- ports and the repo layer (ADR-0007) ----------

REPOS_DIR = 'repos'                  # <home>/repos/<repo>.md: the personal repo override file
REPLACE, ADD, EXTEND = 'replace', 'add', 'extend'   # the port modes
SECURITY_REVIEWER = 'anomaly:security'   # the core security reviewer, as its tokens are keyed in tokens_by_agent
# (port, mode, profile key, core default items), in the order `ports` prints them. A port in
# PER_STACK_PORTS reads one `stack: adapter` line per stack from its key.
PORTS = (
    ('implementer', REPLACE, 'implementers', ('anomaly:implement agent with the build brief',)),
    ('test_writer', REPLACE, 'test_writers',
     ('anomaly:test-writer agent with the test-writer brief, never the implementer',)),
    ('conventions', EXTEND, 'conventions', ("the repo's own docs, only the sections the diff touches",)),
    ('reviewers', ADD, 'reviewers', ('anomaly:code', 'anomaly:feature', SECURITY_REVIEWER)),
    ('gather', ADD, 'gather', ("read the repo's code and docs",)),
    ('tracker', REPLACE, 'tracker', ('local .anomaly markdown, read-only',)),
    ('issue_source', REPLACE, 'issue_source', ('local .anomaly markdown, read-only',)),
    ('ci', REPLACE, 'ci', ('no CI gate',)),
    ('mr', REPLACE, 'mr_tool', ('print the MR body to paste',)),
    ('commit', REPLACE, 'commit_style', ('type(scope): summary',)),
    ('branch', REPLACE, 'branch_pattern', ('feat/<slug>',)),
    ('ui_check', REPLACE, 'verify_ui', ("built-in browser walkthrough of the ticket's UI ACs",)),
    ('feedback', REPLACE, 'feedback', ('built-in browser preview',)),
    ('key_line', REPLACE, 'key_line', (KEY_LINE_CORE,)),
    ('adr_folder', REPLACE, 'adr_folder', ('docs/adr/',)),
    ('reference_source', REPLACE, 'reference_source', ('the user names or saves the files',)),
)
PER_STACK_PORTS = ('implementer', 'test_writer', 'conventions')
SECURITY_LENS = 'security'           # the lens of a `reviewers.security` line; a key of NAMEABLE_LENSES
NAMEABLE_LENSES = {'code': 'anomaly:code', SECURITY_LENS: SECURITY_REVIEWER}  # the lenses a `<lens>: <agent>` line of `reviewers` may name -> the core reviewer it replaces (ADR-0089)
REVIEWERS_KEY = 'reviewers'          # the profile key of the reviewers port; the keys of its `<lens>: <agent>` lines are the lenses above
OVERRIDE_ADAPTER_KEYS = tuple(key for _, _, key, _ in PORTS)   # the port keys the repo override file may set (ADR-0027)
OVERRIDE_NONE = 'none'               # override value (any case): the port takes its core default, ignoring the profile
DEFAULT_HOST_KEY = 'default_host'    # profile key: default host when no CLI flag, ANOMALY_HOST, or live AI env var is set
MODELS_KEY = 'models'                # profile and repo override key: one `role: model [effort]` line per role
USER_STOPS_KEY = 'user_stops'        # profile and repo override key: one `name: auto|ask` line per user stop (ADR-0035)
OVERRIDE_KEYS = (*OVERRIDE_ADAPTER_KEYS, MODELS_KEY, USER_STOPS_KEY)   # every profile key the override file may set (ADR-0027)
MODEL_ROLES = (                      # (role, core default), in the order `ports` prints them
    ('explore', 'sonnet'),
    ('implement', 'sonnet medium'),
    ('implement_wide', 'sonnet'),
    ('digest', 'sonnet'),
    ('survey', 'sonnet'),
    ('review', 'opus'),
    ('review_code', ''),             # never read: MODEL_FALLBACKS gives the value
    ('review_feature', ''),
    ('review_security', ''),
    ('review_combined', ''),         # anomaly:code in combined mode
    ('deep_analysis', 'opus'),
    ('browse', 'sonnet'),
    ('orchestrate', 'opus'),         # the build runner
    ('stress', 'opus'),              # the stress agent, one dispatch per stress lens
    ('label', 'sonnet'),             # the label agent, one dispatch per batch
)
MODEL_FALLBACKS = {                  # a role left out, or set to `none` in the override, takes the resolved role named here
    'review_code': 'review',
    'review_feature': 'review',
    'review_security': 'review',
    'review_combined': 'review_code',   # resolved after review_code, so the chain ends at review
}
MODEL_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')   # a role value is `<model>` or `<model> <effort>`
OVERRIDING_ENV = (                   # (variable, the warning's consequence): the profile's model or effort has no effect
    ('CLAUDE_CODE_SUBAGENT_MODEL_FORCE',
     'it overrides the model of every subagent, so the models below do not take effect'),
    ('CLAUDE_CODE_EFFORT_LEVEL',
     'it overrides the effort level of every dispatch, so the efforts below do not take effect'),
)
SPAWN_DEPTH_ENV = 'CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH'   # `ports` warns when it is an integer below MIN_SPAWN_DEPTH
MIN_SPAWN_DEPTH = 2                  # the build runner is a subagent that dispatches subagents of its own
USER_STOPS = (                       # (name, core default), in the order `ports` prints them (ADR-0035)
    ('context_stop', 'auto'),
    ('last_ticket', 'auto'),
    ('observe_offer', 'auto'),
    ('amend_facts', 'auto'),
    ('high_cap', 'ask'),
    ('outward_confirm', 'ask'),
    ('finish_cap', 'ask'),
    ('open_items', 'ask'),
)
USER_STOP_VALUES = ('auto', 'ask')
MR_LINES_KEY = 'mr_lines'            # profile key only (not in OVERRIDE_KEYS): the MR size budget in changed lines
MR_LINES_DEFAULT = 1500              # core default of MR_LINES_KEY
PARALLEL_TICKETS_KEY = 'parallel_tickets'   # profile key only: the most tickets of one work unit that run at once
PARALLEL_TICKETS_DEFAULT = 4         # core default of PARALLEL_TICKETS_KEY
REPO_COMMANDS = ('verify', 'e2e', 'install', 'codegen', 'hook_path', 'byte_caps', 'wide_tests')   # hook_path: a folder, not a command
INSTRUCTION_FILES = ('CLAUDE.md', 'AGENTS.md')   # a line `<label>: `<text>`` names a command explicitly
EXPLICIT_SCRIPTS = ('verify', 'e2e', 'codegen')  # package.json scripts and Makefile targets named like the command
GUESSED_SCRIPTS = (('verify', 'test'), ('e2e', 'test:e2e'), ('codegen', 'generate'))   # guessed, below the override
MAKE_INSTALL_TARGETS = ('deps',)     # guessed; `make install` usually installs the program itself, so it is not read
LOCKFILES = (('yarn.lock', 'yarn'), ('pnpm-lock.yaml', 'pnpm'), ('bun.lock', 'bun'), ('bun.lockb', 'bun'),
             ('package-lock.json', 'npm'))
DEFAULT_PACKAGE_MANAGER = 'npm'      # package.json with none of the lockfiles above
NO_LOCKFILE_INSTALL = 'npm install --ignore-scripts'   # no lockfile: nothing to freeze (npm ci would fail), no scripts
FROZEN_INSTALLS = {                  # the guessed install per manager: the lockfile as it is, no package scripts (VK D3);
    'npm': 'npm ci --ignore-scripts',
    'yarn': 'yarn install --frozen-lockfile --ignore-scripts',   # Yarn 1 flags
    'pnpm': 'pnpm install --frozen-lockfile --ignore-scripts',
    'bun': 'bun install --frozen-lockfile --ignore-scripts',
}
BUILD_RUNNER_CODEGEN = 'dart run build_runner build --delete-conflicting-outputs'   # pubspec with build_runner
APP_FACTS = ('port', 'width', 'theme_key', 'console_error', 'login_redirect')   # override `ui_check:` block
RISK_PATTERNS_KEY = 'risk_patterns'  # override key: one `- <pattern>` line per extra risk pattern
BASE_KEY = 'base'                    # override key: the base branch the integration branch is cut from
DEFAULT_BASE_BRANCH = 'main'         # the base branch when neither the override file nor origin's HEAD names one
UI_CHECK_KEY = 'ui_check'            # override key: the block of APP_FACTS lines

# ---------- seeded-defect benchmark (`bench score`) ----------

FINDING_SEVERITIES = ('Blocker', 'High', 'Medium', 'Low', 'Nit')   # the reviewers' scale, most severe first
FINDING_STATES = ('observed', 'unverified')   # the state field of a finding line; only the optional cause follows it
BENCH_FOUND_FLOOR = 'Medium'         # a finding on a planted defect counts as found at this severity or above
BENCH_FALSE_HIGH = ('Blocker', 'High')   # a finding this severe that matches no planted defect is a false High
BENCH_WINDOW = 3                     # a finding matches a planted range this many lines to either side
BENCH_MAX_RUNS = 3                   # the median is of at most this many runs
OWASP_2021 = (                       # the public OWASP Top 10 2021 labels and category names
    ('A01', 'Broken Access Control'),
    ('A02', 'Cryptographic Failures'),
    ('A03', 'Injection'),
    ('A04', 'Insecure Design'),
    ('A05', 'Security Misconfiguration'),
    ('A06', 'Vulnerable and Outdated Components'),
    ('A07', 'Identification and Authentication Failures'),
    ('A08', 'Software and Data Integrity Failures'),
    ('A09', 'Security Logging and Monitoring Failures'),
    ('A10', 'Server-Side Request Forgery'),
)

# ---------- pre-merge check and seam ledger ----------

SHORT_SHA_CHARS = 12                 # a commit id as shown in a message
SEAM_BULLET = '- '                   # a seam ledger line: `- <name> · <owner file> · replaces <old way> (ticket NN)`
SEAM_REPLACES = 'replaces'           # the word before the old way; the parts are joined by TICKET_FIELD_SEPARATOR

# ---------- mr put, ready and show ----------

MR_ADAPTERS = ('glab', 'gh')         # the `mr` profile values that name an MR tool wrapper (glab.py, gh.py)

# ---------- ci watch and ci log ----------

CI_ADAPTERS = ('glab',)              # the `ci` profile values that name a CI tool wrapper
CI_PASSED, CI_FAILED, CI_RUNNING, CI_DEAD, CI_NO_PIPELINE, CI_DENIED = 0, 1, 3, 4, 5, 6   # exit codes; 2 is the error contract
CI_DEFAULT_MAX_MIN = 8               # `ci watch` waits about this long: polls are counted, the tool calls come on top
CI_POLL_SECONDS = 30                 # between two looks at a running pipeline
CI_ATTEMPTS = 3                      # tries of one CI tool call before a network error is final
CI_RETRY_SECONDS = 5                 # pause before retry n is n times this
CI_TRACE_LINES = 40                  # failure lines shown per failed job

# ---------- risk ----------

# (area, fnmatch globs) in the order `risk` prints them. A glob is matched in lower case against the
# whole repository-relative path and against its file name, so `*auth*` finds src/auth/x.py and
# `.env*` finds app/.env.local. The repo layer adds its own globs as one more area, RISK_REPO_AREA.
RISK_AREAS = (
    ('auth', ('*auth*', '*login*', '*logout*', '*session*', '*token*', '*password*', '*permission*', '*role*',
              '*oauth*', '*jwt*', '*cookie*', '*csrf*')),
    ('input parsing and execution', ('*parse*', '*deserializ*', '*pickle*', '*upload*', '*multipart*',
                                     '*subprocess*', '*shell*', '*exec*', '*.sql', '*migrat*')),
    ('secrets or config', ('.env*', '*config*', '*settings*', '*secret*', '*credential*', '.gitlab-ci.yml',
                           '.github/workflows/*', '.circleci/*', 'jenkinsfile', 'dockerfile*', '*.pem', '*.key',
                           '*.crt', '*.p12', '*.pfx')),
    ('dependencies', ('package.json', *(lockfile for lockfile, _ in LOCKFILES), '*.lock',
                      'pubspec.*', 'go.mod', 'go.sum', 'pyproject.toml', 'requirements*.txt')),
    ('network calls', ('*fetch*', '*axios*', '*http*', '*urllib*', '*requests*', '*socket*', '*grpc*')),
)
RISK_REPO_AREA = 'repo layer'        # the area of the globs `risk_patterns` adds; matched in the case written
# core glob -> file-name globs that cancel it: a design-token file is not auth code. Only that glob is
# cancelled, so src/auth/designTokens.ts still matches `*auth*`.
RISK_GLOB_EXCEPTIONS = {
    '*token*': ('*designtoken*', '*design-token*', '*design_token*', '*tokens.css', '*tokens.scss', '*tokens.less'),
}

LATE_RESUME_SECONDS = 5 * 60        # a message to a spawn this long after its previous entry finds a cold 5-minute cache
REPLY_WAIT_SECONDS = 5 * 60         # `reply_min` counts at most this much of one wait for the user

BUNDLE_STOP = 'anomaly: {bundle} stopped at {step} (exit {code})'   # the stderr line of a bundle that a step stopped; `backfill` reads it
SESSION_NAME_PREFIX = 'session name: '   # the printed line that names a session; `worklog start` prints it, the title hook reads it
SESSION_NAME_SEPARATOR = ' · '       # between the parts of a session name: `<unit> · <stage>` and ` · <NN>`
SESSION_NAME_FROM = 'from '          # before the ticket number in a conduct session name: `<unit> · conduct · from <NN>`
WORKLOG_LABEL = 'worklog'            # starts the error texts of the `worklog` command and of unit_report.NoUnitLines
BACKFILL_STAMPS_FILE = 'backfill-transcripts.json'   # in the data folder, never committed: {home, transcripts: {transcript: {size, mtime, rebuilt, failed}}} of the last good run
RAISED_FINDINGS_FILE = 'raised-findings.jsonl'   # in home: one row without text per finding line a reviewer raised, written by `raised collect`
RAISED_TEXT_FILE = 'raised-text.jsonl'   # in home: the path, line, problem and fix of a stored finding, by its id
RAISED_SCAN_FILE = 'raised-scan.json'   # in home: the stamps of the transcripts the last `raised collect` read
RAISED_LOCK_FILE = 'raised.lock'   # in home: held by a `raised collect` run from reading the stored rows to the end of its writes (ADR-0026)
RAISED_LABELS_FILE = 'finding-labels.jsonl'   # in home: one row per label of a raised finding; a row is only appended, and only `--relabel-other` drops a model `other` cause
RAISED_PENDING_LABELS_FILE = 'pending-labels.jsonl'   # in the project's `.anomaly/raised/`: label rows written while home was read-only
RAISED_PENDING_LOCK_FILE = 'pending.lock'   # beside RAISED_PENDING_LABELS_FILE: held while a run reads or writes it
RAISED_PROJECT_DIR = Path('.anomaly') / 'raised'
RAISED_CAUSES = {   # the cause label values, in order, each with its meaning; `other` stays last (ADR-0095, Context table)
    'docs-stale': 'a doc is stale after a change',
    'weak-test': 'a test cannot fail, or is timing-based',
    'unstated-behaviour': 'a behaviour was chosen silently, where nothing states it',
    'duplicate': 'a helper, constant or test setup is duplicated',
    'untrue-name': 'a name, comment or id is no longer true',
    'failure-path': 'a failure path is mis-mapped or swallowed',
    'unvalidated-input': 'an input is not validated',
    'untested-branch': 'a new branch or path has no test',
    'race-order': 'a race, an ordering or a lifecycle problem',
    'unbounded-work': 'work that is unbounded or unthrottled',
    'missing-guard': 'a state or ownership guard is missing',
    'data-safety': 'a missing index or constraint, or an unsafe migration',
    'unclear-text': 'instruction or doc text that is unclear, cannot apply, or contradicts another rule',
    'layout': 'line length, alignment, wrap or numbering order',
    'wrong-result': 'a wrong value or answer on some input',
    'rule-broken': 'a written rule of the repository is broken',
    'other': 'none of the above',
}
RAISED_ORIGINS = {   # the origin label values, in the order of the questions that pick them (explore/origin-rules.md)
    'review': 'the finding is wrong: it misreads the ticket or objects to what the ticket asks for or allows',
    'spec': 'the ticket is silent on the point, or its own text holds the flaw',
    'slice': 'the ticket implies a change in a place its Touches line does not list',
    'convention': 'a rule of the repository that lives outside the ticket, which the ticket does not cite',
    'test': 'the defect is in a test, or a test for a stated criterion is missing',
    'implement': 'the ticket states what is needed, or plain craft in a touched file was not done',
}
RAISED_CAUSE_BATCH_LIMIT = 100   # rows of one `raised batch cause` file when `--limit` is not given
RAISED_ORIGIN_BATCH_LIMIT = 5   # ticket packets of one `raised batch origin` folder when `--limit` is not given
RAISED_ORIGIN_RULES = """# Origin rules

Judge a finding only from the ticket in its own packet. Ask the questions in order and stop at the first yes.

1. `review`: Is the finding WRONG? It misreads the ticket, or it objects to something the ticket explicitly asks for or allows. A finding that is right but needs the owner's decision is NOT `review`; go on.
2. `spec`: Is the ticket silent on the behaviour or wording the finding is about, so the implementer had to choose? Or does the flaw sit in the ticket's own text (an acceptance criterion, a decision line, a term it uses), so an implementer who followed the ticket exactly would still get the finding? An `Open:` or `decision` note in the ticket about the same point is a sign of this.
3. `slice`: Do the ticket's own criteria or decisions imply a change in a file or place that its `Touches:` line (or stated scope) does not list, and the finding is about that missed place?
4. `convention`: Is the finding about a rule of the repository that lives outside the ticket (a naming, citing, layout, numbering or style convention, a rule of another doc) and the ticket does not state or cite that rule?
5. `test`: Is the defect in a test, or is it a missing test, for a criterion the ticket states?
6. `implement`: Otherwise: the ticket states what is needed, or it is plain craft in a file the change touched (a bug, a stale doc, comment or name, a duplicate), and the implementer did not do it.

Rules: one value per finding; never a value outside the six. Evidence is the ticket line the label rests on: an AC id, a D id, a ticket field name (`Touches`, `Open`, `Notes`), or `not in ticket`. Confidence is `unsure` only when a later question would also be a yes and the ticket cannot decide; then the other value is named as `alt`.

Reply line: `<finding id> · origin: <value> · <sure|unsure> · <evidence> · alt: <value|none>`.
"""

# ---------- skill eval cases ----------

BENCH_SKILL_MIN_CHECKS = 2           # a case with fewer checks than this is refused
BENCH_SKILL_MAX_FILES = 200          # changed files of one run that are read; the others are counted as skipped
BENCH_SKILL_MAX_FILE_BYTES = 1_000_000   # a changed file over this size is not read and is counted as skipped
BENCH_SKILL_MAX_DIFF_LINES = 2_000   # a longer text is not diffed: that takes quadratic time before the run is kept
BENCH_SKILL_WHERE = ('answer', 'files', 'both')   # where a check looks: the final answer, the changed files, either
BENCH_SKILL_MINUTES = 15             # the wall-time limit of one `bench skill` run without `--max-minutes`
BENCH_SKILL_MODEL = 'opus'           # the model of both arms of `bench skill` without `--model`

# ---------- measure ----------

MEASURE_UNREADABLE_SHOWN = 5         # measure's `not readable:` line names this many sessions at most and counts the rest

# ---------- calibrate: the limits of a per-ticket metric ----------

VERDICT_MIN_TICKETS = 20             # fix rounds per ticket: this many counted tickets before the fix and since ...
VERDICT_MIN_UNITS = 5                # ... from this many work units on each side
EXPERIMENT_CHECK_TICKETS = 40        # due after this many counted tickets since the fix, from VERDICT_MIN_UNITS units

# ---------- stale: repeated problems ----------

STALE_REPEATED_DAYS = 60             # problems seen 2 or more times and quiet for longer are offered as stale

# ---------- the backlog limit ----------

BACKLOG_LIMIT = 150                  # open or reopened problems; above it calibrate offers to close some as stale
BACKLOG_QUIET_DAYS = 14              # ... only problems quiet for longer than this
EFFORT_WINDOW_DAYS = 30              # the plan's effort line: problems first seen in this many days, today included

# ---------- skill eval history ----------

BENCH_SKILL_RUNS_FILE = 'bench-skill-runs.jsonl'   # one row per `bench skill` run, in the anomaly home

# ---------- eval spend: what the paid bench sessions of one calendar month cost ----------

EVAL_MONTH_KEY = 'eval_month_usd'    # profile key only (not in OVERRIDE_KEYS): the eval cap in list-price dollars
EVAL_MONTH_DEFAULT = 75              # core default of EVAL_MONTH_KEY
EVAL_SCRATCH_PREFIXES = (            # (bench command, prefix of its scratch folder), in the order the digest splits
    ('bench run', 'anomaly-bench-'),
    ('bench skill', 'anomaly-bench-skill-'),
    ('bench replay', 'anomaly-replay-'),
)

# ---------- web responses ----------

MAX_RESPONSE_BYTES = 5 * 1024 * 1024   # a response this big or bigger counts as not read in full

# ---------- finding lines ----------

SEVERITY_WORDS = '|'.join(FINDING_SEVERITIES)
FINDING = re.compile(
    rf'^\s*-\s+\[(?P<severity>{SEVERITY_WORDS})\]\s+(?P<path>\S.*?):(?P<line>\d+)\s+—\s+'
    r'(?P<problem>.*)\s+—\s+fix:\s*(?P<fix>.*?)\s+—\s+(?P<state>' + '|'.join(FINDING_STATES) + r')(?:[\s(.,;:][^—]*?)??'
    r'(?:\s+·\s+cause:\s*(?P<cause>[\w-]+)\s*)?$')
LOOKS_LIKE_FINDING = re.compile(rf'^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*)?\[(?:{SEVERITY_WORDS})\]', re.IGNORECASE)
