# E-Voting Using Blockchain

A beginner-friendly college engineering mini-project: HTML, CSS and JavaScript frontend, Python Flask server, SQLite local database, Solidity smart contract, and an Ethereum local chain (Ganache). The application supports administrator election setup, voter registration/login, one vote per voter per election, on-chain vote totals, transaction receipts, and results.

> **Important:** This is a classroom demonstration, not a production or legally valid voting system. Do not use it for real elections or put real voter data on a public network.

## What this project does

- Admin signs in, creates draft elections, adds/edits/removes candidates, opens/closes elections, and sees registered voters and results.
- Voters register, sign in, see active elections, choose one candidate, and receive a transaction reference.
- The Flask server verifies each account and tracks whether it has voted in a separate local table. The smart contract also rejects a repeated, election-specific HMAC nullifier.
- The blockchain transaction is sent by the Ganache relayer account, not by the voter's MetaMask account. A ballot record contains the election, candidate, transaction hash, and timestamp—but **no voter ID or voter foreign key**. Eligibility status is kept separately from the ballot choice. The confirmation reference is kept in the voter's signed browser session, not as a voter-to-ballot database link.
- Results come from the deployed contract. If Ganache is unavailable, the result page clearly labels the local receipt fallback.
- MetaMask is optional and is only used by the navigation button to show that the browser can connect to a wallet/network. The wallet address is not sent to Flask and is not used to cast a vote. Web3.js is used by the JavaScript deployment script and for the optional wallet network check; Flask uses web3.py.

## Project layout

```text
evoting/
├── app.py                         # Flask routes, authentication, election workflow
├── blockchain.py                  # Flask-to-Ganache Web3.py adapter
├── contracts/
│   └── Election.sol               # Solidity election registry, nullifier, vote counts
├── scripts/
│   ├── deploy.js                  # Compile and deploy contract with solc + Web3.js
│   ├── make_presentation.js       # Generate the PowerPoint slides
│   ├── start.js                   # Starts private Ganache, deploys, and launches the web app
│   └── serve.py                   # Cross-platform production WSGI server
├── templates/                     # Home, login, registration, dashboards, voting, results
├── static/
│   ├── css/style.css              # Responsive design
│   └── js/app.js                  # Confirmation prompts and optional MetaMask connection
├── tests/test_app.py              # Flask application tests (fake blockchain)
├── docs/
│   ├── PROJECT_REPORT.md          # Mini-project report
│   └── VIVA.md                    # Viva questions and answers
├── artifacts/election.json        # Created by deployment; do not edit by hand
├── instance/evoting.sqlite3       # Created automatically at first Flask start
├── requirements.txt               # Python packages
├── package.json                   # Node packages and deploy/presentation commands
├── package-lock.json              # Reproducible Node dependency versions
├── Dockerfile                     # One-container portable deployment
├── render.yaml                    # Render Blueprint configuration
└── .github/workflows/ci.yml        # GitHub Actions tests and contract compilation
```

## Requirements

Install these once:

1. **Python 3.11 or newer** (the project has also been checked with Python 3.13).
2. **Node.js LTS** and npm.
3. Ganache and the Web3 tooling are installed by `npm install`; the one-command demo does not need the desktop app.
4. **MetaMask browser extension**, optional.
5. **Visual Studio Code** and its Python extension.

The desktop Ganache quickstart commonly listens on `http://127.0.0.1:7545`. Confirm the RPC URL and chain ID shown by your Ganache workspace. Keep Ganache local; do not expose its RPC endpoint to the internet.

## Step-by-step VS Code setup (Windows PowerShell)

1. Open the `C:\evoting` folder in VS Code (`File > Open Folder`).
2. Open **Terminal > New Terminal**. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, for this terminal only you may run:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\.venv\Scripts\Activate.ps1
   ```

3. Install the Python and JavaScript dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   npm install
   ```

4. Run Ganache, deploy the contract, seed a sample election and launch the website:

   ```powershell
   npm run demo
   ```

   The command starts a private local Ganache chain on port `8545`, deploys the contract, seeds the sample election and starts the web server on port `5000`. Keep the terminal open while you use the website. Each start creates a clean, temporary demo database.

5. (Optional) Connect MetaMask to the **local** chain:
   - In MetaMask, choose **Add network > Add a network manually**.
   - Network name: `Ganache Local`; RPC URL: `http://127.0.0.1:8545`; Chain ID: `1337`; currency symbol: `ETH`.
   - The app's “Connect wallet” button only checks the network connection. Voting does not ask MetaMask to sign or send a transaction.

6. Open **http://127.0.0.1:5000**. Press `Ctrl+C` in the terminal to stop.

### Demo accounts

The demo startup creates these accounts by default:

| Role | Email | Password |
|---|---|---|
| Administrator | `admin@example.com` | `Admin123!` |
| Voter | `voter@example.com` | `Voter123!` |
| Backup demo voter | `voter2@example.com` | `Voter123!` |
| Backup demo voter | `voter3@example.com` | `Voter123!` |

These are public demo credentials. Do not use them for real services or enter real personal data in a hosted demo. Startup also creates an active **Student Council Demo Election** with Aarav Sharma, Maya Patel, and Rohan Mehta, so the sample voter can go directly from sign-in to a ballot. New voters can register through the site. Voter IDs for this prototype are self-entered and are **not independently verified**.

## Create and run a complete election

1. Sign in as the demo administrator.
2. Create an election with a title and optional description.
3. Add at least two candidates, each with a short symbol. Candidate add/edit/delete controls only work while the election is a draft.
4. Select **Open election**. Flask submits candidate IDs to the contract and opens it on Ganache. If the chain is unavailable or not deployed, the UI reports the error and the election remains a draft.
5. Sign out and sign in as the demo voter, or register a second voter using a different email and voter ID.
6. Select the active election, review the candidates, choose one, and confirm. A server-side nullifier and account status prevent a second ballot; the contract independently rejects reuse of that nullifier.
7. Open the confirmation and results pages. The receipt includes a transaction hash. The results page reads candidate totals from the contract.
8. As administrator, select **End voting** to close the contract election and publish the final results.

## Tests and presentation

With the Python virtual environment active:

```powershell
python -m unittest discover -s tests -v
```

The automated tests use a temporary SQLite file and a fake chain adapter, so they do not need Ganache. The actual contract was also deployed to Ganache and the admin setup, vote, repeated-nullifier rejection, tally, and privacy-schema flow were exercised end to end.

Generate or refresh the PowerPoint after `npm install`:

```powershell
npm run presentation
```

The slides are written to `docs/E-Voting-Using-Blockchain.pptx`. Supporting report and oral-exam questions are in `docs/PROJECT_REPORT.md` and `docs/VIVA.md`.

## Put it on GitHub and deploy it for another device

GitHub Pages serves static files only; it cannot run this Flask application or its blockchain. Use the included Docker setup and the Render Blueprint to deploy a complete web server plus private Ganache chain. The resulting HTTPS website can be opened from another computer or phone.

### 1. Upload the project to GitHub

Create a new **empty** GitHub repository (do not add a README or license; those files are already here). Install Git for Windows if `git` is not recognized. In a terminal opened in `C:\evoting`, run:

```powershell
git init -b main
git add .
git commit -m "Prepare deployable e-voting demo"
git remote add origin https://github.com/YOUR-GITHUB-NAME/e-voting-using-blockchain.git
git push -u origin main
```

Replace `YOUR-GITHUB-NAME` with your GitHub account name and use the exact repository URL GitHub shows you. Sign in if Git prompts you. Do not upload `.env` files, passwords, private keys, `node_modules`, or generated chain artifacts. The included `.gitignore` and `.dockerignore` exclude local databases and generated secrets/artifacts.

Alternatively, in VS Code install the **GitHub Pull Requests and Issues** extension, sign in, and use **Publish to GitHub** from Source Control.

### 2. Deploy from the GitHub repository

1. Sign in to Render and choose **New > Blueprint**.
2. Connect the GitHub repository you just uploaded and select the `main` branch.
3. Render reads `render.yaml`, builds `Dockerfile`, and starts the web app with its own local Ganache chain.
4. Wait for the deployment to become **Live**, then open the `.onrender.com` URL Render provides. Test `/healthz` (it should return `{"status":"ok"}`), then sign in with the sample accounts above.
5. From a phone or another computer, open the same HTTPS URL. No MetaMask installation is needed to demonstrate registration, voting, or results.

The application binds its web server to the port Render provides. Ganache listens only on the container's loopback interface and is not exposed as a public RPC service. Render creates `FLASK_SECRET_KEY` for the deployment and the app uses secure session cookies over HTTPS.

**Hosted demo lifecycle:** the hosted demo deliberately uses a temporary SQLite database and a fresh local chain. Its sample users and active example election are recreated at startup. Votes and newly registered accounts disappear when the free service sleeps, restarts, or is redeployed. The free host may take a minute to wake after inactivity. This avoids pretending that ephemeral local-chain state is durable; do not use this deployment for a real election or persistent records.

### Run the same container locally

Install Docker Desktop, then from the project root:

```powershell
docker build -t evoting-blockchain-demo .
docker run --rm -p 5000:10000 -e PORT=10000 evoting-blockchain-demo
```

Open `http://127.0.0.1:5000`. Stop with `Ctrl+C`.

## Expected screen descriptions

- **Home:** navy/teal branding, “Every voice. One trusted record.” hero, three short process steps, elections list, and a conspicuous educational-use warning.
- **Registration/login:** responsive forms with validation, field limits, helpful inline feedback, and demo account hint on sign-in.
- **Admin dashboard:** draft election and candidate forms, election actions, editable draft candidates, a voter registry, and a local-demo security warning.
- **Voter dashboard/ballot:** election status cards and candidate cards with symbols; the ballot requires one selected candidate and a confirmation prompt.
- **Confirmation/results:** vote receipt with transaction hash but no candidate choice; candidate-by-candidate counts, total votes, and a winner/tie/no-votes label.

## Design and security notes

- Passwords are stored as Werkzeug password hashes; SQL statements use placeholders; protected form submissions require a session CSRF token; admin and voter routes check roles.
- On-chain vote calls include the candidate ID and a one-time HMAC nullifier. Only the contract owner/relayer can submit ballots. The transaction sender is the local relayer, and the contract emits only election/candidate IDs—not voter identity or nullifier. Blockchain transaction inputs and vote totals are public, so this is not cryptographic ballot secrecy.
- The local database retains voter eligibility status separately from candidate selection. Receipt rows intentionally have no voter ID; an administrator cannot use this screen to look up a voter's choice.
- A local admin controls the Flask server, database, secret, and relayer. That trust model, self-entered voter ID, side channels, device malware, coercion, chain reorganization, backups, and outage recovery make this unsuitable for a real election. See the report for the full limitations.
