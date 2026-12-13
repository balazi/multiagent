# Multi-Agent Banking Assistant

A Google ADK project with a manager agent that routes banking questions to a
deposit-account agent or a loan-account agent. Both agents use Google MCP
Toolbox to access the MySQL `bank` database. Loan applications are evaluated
through a sequential workflow that performs independent checks in parallel.

## Project layout

- `starter/deposit/` — read-only deposit balances and transaction history.
  Deposit writes are disabled.
- `starter/loan/` — loan account information and the loan-analysis workflow.
- `starter/manager/` — A2A routing agent.
- `starter/docs/` — MySQL schema/sample data and the two loan reference PDFs.
- `testing/test_scenarios.csv` — sample conversation scenarios.

## Requirements

- Python 3.10+
- Google Cloud SDK and an authenticated Google Cloud account with Vertex AI
  access
- A MySQL database containing the schemas in `starter/docs/deposit.sql` and
  `starter/docs/loan.sql`
- The Toolbox executable in `starter/toolbox/`
- The loan PDFs uploaded to a Google Cloud Storage bucket

The course VM Lab can be used instead of a local Python environment. In the
VM Lab, follow the course ADK setup guide and authenticate with
`gcloud auth application-default login --no-launch-browser`.

## Setup

Run these commands from the repository root in PowerShell:

```powershell
Set-Location .\starter
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env-sample .env
```

In the VM Lab, activate the course environment instead:

```bash
source /voc/course/public/adk/bin/activate
```

Edit `starter/.env` and set your values for:

- `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` (`global`)
- `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, and `MYSQL_PASSWORD`
- `CUSTOMER_ID` (sample data uses `1`)
- `LOAN_POLICY_GCS_URI` and `LOAN_CUSTOMER_INFO_GCS_URI`, the `gs://` paths
  of the uploaded PDFs
- `LOAN_MANAGER_REVIEWER_ID`, the configured reviewer identifier used for
  internal review audit records
- `TOOLBOX_URL`, `DEPOSIT_AGENT_URL`, and `LOAN_AGENT_URL` if using
  non-default endpoints

Upload the reference documents (replace `YOUR_BUCKET` with your bucket):

```powershell
gcloud storage cp .\docs\loan-policy.pdf gs://YOUR_BUCKET/loan-policy.pdf
gcloud storage cp .\docs\loan-customer-info.pdf gs://YOUR_BUCKET/loan-customer-info.pdf
```

Apply `starter/docs/deposit.sql` and `starter/docs/loan.sql` to the `bank`
database before starting the agents. The SQL files create and populate the
tables used by the Toolbox tools.

For a local Cloud SQL connection, use the Google Cloud SQL Auth Proxy rather
than opening the database to arbitrary public IP addresses. Start it in its own
terminal, replacing the connection name with the value for your instance:

```powershell
cloud-sql-proxy --address 127.0.0.1 --port 3306 --enable-builtin-metrics=false PROJECT_ID:REGION:INSTANCE_NAME
```

Set `MYSQL_HOST=127.0.0.1` and `MYSQL_PORT=3306` in `.env` when using the proxy.
The Toolbox still needs a valid MySQL username and password; the proxy secures
the connection but does not replace database authentication. See the
[Cloud SQL Auth Proxy documentation](https://cloud.google.com/sql/docs/mysql/sql-proxy)
for installation and required IAM permissions.

The active Google account needs permission to read the loan PDFs from Cloud
Storage. Do not submit `.env`, virtual environments, or ADK session data in
`.adk` directories; these can contain credentials or customer information.

## Run locally or in the VM Lab

Start the Toolbox server in one terminal from `starter`:

```powershell
Get-Content .\.env | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)=(.*)$') {
    [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
  }
}
.\toolbox\toolbox.exe --configs .\deposit\tools.yaml,.\loan\tools.yaml,.\loan_manager\tools.yaml --port 5001
```

Run each A2A service in its own terminal from `starter`:

```powershell
.\.venv\Scripts\python.exe .\serve_a2a.py --agent manager
```

```powershell
.\.venv\Scripts\python.exe .\serve_a2a.py --agent deposit
```

```powershell
.\.venv\Scripts\python.exe .\serve_a2a.py --agent loan
```

```powershell
.\.venv\Scripts\python.exe .\serve_a2a.py --agent loan_manager
```

The manager endpoint is `http://127.0.0.1:8010/a2a/manager`, deposit is
`http://127.0.0.1:8001/a2a/deposit`, loan is
`http://127.0.0.1:8002/a2a/loan`, and internal loan review is
`http://127.0.0.1:8004/a2a/loan_manager`. The loan server includes the ADK
service is isolated from the customer-facing manager. For the loan agent web
UI, start a separate local terminal from `starter`:

```powershell
.\.venv\Scripts\adk.exe web --port 8003 .
```

Select `loan` in the UI for workflow demonstrations. Capture approval and
rejection screens only after the actual A2A, MySQL, and Vertex AI-backed
workflow completes.

The API servers are unauthenticated and default to loopback. Keep the loan
manager service on a trusted local machine; do not expose it publicly. Add
real authentication and authorization before any non-local deployment.

## Verify

- Open `http://127.0.0.1:8010/a2a/manager/.well-known/agent-card.json` and
  confirm the manager card loads.
- Open the deposit, loan, and loan-manager agent-card URLs on their configured
  ports and confirm each card loads.
- Use an A2A client against `http://127.0.0.1:8010/a2a/manager` to try the
  conversations in `testing/test_scenarios.csv`.
- From the repository root, run the offline suite with
  `.\starter\.venv\Scripts\python.exe .\testing\run_rubric_tests.py`; it writes
  the required CSV, JSON, and TXT results to `testing/`.
- Confirm total-deposit requests are refused and requests to add funds are
  declined without modifying an account.
- Try both an existing loan question and loan applications at supported and
  unsupported amount/type boundaries. Customer responses must not reveal
  policy thresholds or internal ratings.
- Use the internal loan-manager endpoint only for pending application review;
  review updates require a configured reviewer identifier and native
  confirmation.

## Dependencies

See `starter/requirements.txt` for Google ADK, the A2A SDK HTTP-server extra
(needed by `serve_a2a.py`), and Toolbox client dependencies.
