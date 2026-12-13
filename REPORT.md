# Multi-Agent Banking Project Report

## Architecture

- **Manager** (`starter/manager/`) answers general service questions and routes
  deposit and loan requests to their respective agents over A2A.
- **Deposit** (`starter/deposit/`) provides account-specific balances and
  transaction queries. It does not expose a total across all deposit accounts.
  Its minimum-balance tool returns only a boolean comparison for loan screening.
  Deposit writes are disabled, including for confirmed requests.
- **Loan** (`starter/loan/`) handles loan-account queries and preliminary
  application screening. Its workflow coordinates extraction, account lookup,
  policy/profile document evaluation, and the final decision.
- **Loan manager** (`starter/loan_manager/`) is an internal review agent for
  saved applications. Review updates require confirmation and a configured
  reviewer identifier.
- Each agent has an `agent.json` card. `starter/serve_a2a.py` serves an agent
  separately, and the cards advertise the corresponding A2A URL. Database
  credentials are read from environment variables; `starter/.env` is ignored
  by Git and must not be submitted.

## Loan approval orchestration

1. A request-extraction agent normalizes the loan type, amount, and purpose in
   parallel with the outstanding-loan lookup. The policy PDF and customer
   profile are evaluated sequentially to limit model quota bursts. LLM
   sub-agents use ADK `output_schema` and `output_key` state.
2. Deterministic Python logic selects the supported policy band and calculates
   minimum equity from existing debt plus requested principal. It does not use
   an LLM for arithmetic.
3. The loan workflow calls the deposit agent over A2A. The deposit agent
   compares the deposit total with the required minimum and returns only true or
   false.
4. A deterministic decision checks the policy criteria, rating, and equity
   result. Missing or inconsistent information is referred to a loan officer.
   An approval is preliminary and says a loan officer will contact the
   applicant. A rejection does not disclose ratings or policy thresholds.
5. Completed checks are stored for internal review; incomplete checks are
   not saved as completed applications.

The supplied policy has overlapping amount ranges at exactly $500 and $5,000
for personal loans. The implementation assigns those boundary amounts to the
higher next band; this is covered by boundary tests and should be confirmed by
the bank before production use.

## Test results and evaluation

The latest offline run passed **16 tests** with no failures or errors. The suite
covers policy boundaries, deterministic equity math, safe approval/rejection
messages, a deterministic pre-model refusal for aggregate deposit-balance
requests, absence of deposit write tools, and all four mocked A2A
agent-card routes. The machine-readable results are in
`testing/test_results.csv`, `testing/test_results.json`, and
`testing/test_results.txt`.

**Strength:** policy decisions and arithmetic are deterministic, unsupported
or inconsistent criteria fail closed to referral, and the deposit API does not
return an aggregate balance.

**Area for improvement:** the tests do not exercise live Vertex AI document
access, MySQL queries, cross-agent A2A calls, or the browser UI. The Cloud SQL schema
and sample data have been applied, and live Toolbox read queries and passing,
failing, and missing-customer equity comparisons have been checked. Vertex AI
and GCS document access have also been exercised. These checks do not replace
an end-to-end approval and rejection; see the live-evidence status below.

The public services and Toolbox have no production authentication or
authorization. Deposit modifications are disabled, but other capabilities
still need authentication and authorization. Do not deploy these services
beyond a trusted test environment.

### Live-evidence status

The loan web UI completed a preliminary approval for a personal-loan test and
a rejection for an auto-loan test. Both runs exercised the deposit agent over
A2A, returned a boolean equity result, and recorded a saved application in
session state. The rejection response did not reveal the policy or rating.
See `testing/screenshots/loan-approval.png` and
`testing/screenshots/loan-rejection.png`. The approval was captured before the
balance lookup was changed; the rejection used the updated lookup. Subsequent
approval retests on the updated code failed with Vertex AI 429 quota errors
before completing the decision; one reached the equity check. A later retry
after disabling deposit writes also hit the quota before a decision.

The deposit UI refused a combined-balance request. After deposit writes were
disabled, it also refused a request to add funds even when the request claimed
confirmation. The agent and Toolbox no longer include a deposit write tool.
See `testing/screenshots/deposit-guardrail.png` and
`testing/screenshots/deposit-write-refused.png`.

An earlier live rejection attempt hit Vertex AI's input-token quota after an
LLM repeatedly called the balance tool. The lookup was changed to a
deterministic agent that calls the tool once and validates its structured
result; the subsequent rejection completed. Model quota and external service
availability remain operational risks, as shown by the later approval retest.
A live manager test selected the deposit agent but the remote agent failed
with the same quota error, so a complete manager-routed answer is not yet
verified.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| An LLM can misread a policy or customer document and produce unsupported facts. | Require structured outputs, compare extracted policy values with the deterministic supported policy matrix, and refer missing or inconsistent results to a human loan officer. |
| Sensitive account or customer information could be disclosed through responses, logs, or agent-to-agent calls. | Keep the aggregate deposit balance out of tool results, return only a boolean for equity checks, restrict queries to the configured customer, and apply least privilege, secure transport, and redaction to deployment logs. |
| Non-deterministic agent behavior could be mistaken for a binding credit decision. | Keep math and final screening rules deterministic, label approvals as preliminary, and require a loan officer to review final decisions. |
| The A2A endpoints and internal review service have no production authentication and could be abused if exposed. | They default to loopback; keep them private until authentication, authorization, reviewer identity validation, and audit controls are implemented and tested. |

## Future improvements

1. Add authenticated A2A endpoints with role-based access, secret rotation, and
   immutable audit records for applications, approvals, and reviews.
2. Expand integration coverage with isolated test databases and controlled
   Vertex/GCS fixtures, including more customer profiles, every supported loan
   type, amount boundaries, retries, and service failures.
3. Add production monitoring for decision referrals, tool failures, latency,
   policy-version changes, and potential privacy violations.
4. Have the bank resolve ambiguous policy boundaries and version the
   approved policy matrix before accepting real applications.
