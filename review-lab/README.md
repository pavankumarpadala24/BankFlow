# BankFlow Review Lab

This standalone, AI-assisted exercise demonstrates simulated payment screening and reliable event processing. The lab reads synthetic files independently of BankFlow. It has no access to real accounts and cannot move money. The scores, sample registry and watchlist are fictional. This exercise does not verify anyone’s identity or establish legal compliance.

## Start with the offline demo

From the repository root, change into `review-lab`. Use Python 3.10 or later. The offline path needs only the standard library. On Windows, replace `python3` with `py` if needed.

```sh
python3 review.py
python3 -m unittest -v
python3 review.py --transfer transfer.json --applicant business
python3 review.py --db cases.db
python3 review.py --db cases.db
```

The example transfer contains 15,000,000 paise, or INR 1,50,000. Its registered business and owner pass the simulated checks, but the amount triggers a review. The two database runs print the same outcomes. To verify that only six rows exist, run this command.

```sh
python3 -c "import sqlite3; print(sqlite3.connect('cases.db').execute('select status, count(*) from cases group by status').fetchall())"
```

| Input | Expected result | Explanation |
| --- | --- | --- |
| T1 | CLEAR | The document matches the individual. |
| T2 | REVIEW | The document has expired. |
| T3 | REVIEW | A registered business has a high-value transfer and rapid activity. |
| T4 | REVIEW | The declared owner differs from the registry and matches a fictional watchlist ID. |
| T5 | REVIEW | The business is inactive. Its owner matches the fictional list and both payment flags fire. |
| T6 | CLEAR | The registration and ownership match, with no payment flags. |

## Trace the rules

- **Know your customer (KYC).** The lab compares the applicant ID with a mock document record and checks document status.
- **Know your business (KYB).** It compares the declared and registered owner sets, verifies that the company is active and checks each declared owner.
- **Anti-money laundering (AML) exercise.** An amount at or above INR 1 lakh or a rapid-activity flag sends a transfer for review. BankFlow determines rapid activity. This lab consumes that flag and does not reconstruct account history.
- **Review priority.** Each amount or activity flag adds 20 points. Each other reason adds 40. The score stops at 100. Any reason requires review. CLEAR describes the demo rules only.
- **Retries.** SQLite stores the canonical event and result under the transfer ID. An identical retry returns the saved result. Reusing an ID with a different amount or applicant raises a conflict.

To try a synthetic BankFlow transfer, copy one fictional transfer object from the snapshot's transfers array into a JSON file. The required fields are `id`, `order.amount` in integer paise and the boolean `rapid`. Choose the applicant fixture yourself. The CLI drops unrelated fields including the memo. No document, bank or personal data should be entered.

## Automated checks

The [Review lab workflow](../.github/workflows/review-lab.yml) runs three independent checks on changes to this directory or the workflow.

| Job | What it verifies |
| --- | --- |
| python | Runs the unit tests and compares every fixture decision against the expected JSON lines. |
| rabbitmq | Exercises publisher confirmations, duplicate handling and dead letters, then compares persisted worker results before and after a restart. |
| kubernetes | Builds the image, creates a temporary kind cluster, runs Terraform validation and applies the Job. Compares the six results from the pod logs to the same expected file. |

Run `bash check-broker.sh` for an isolated Docker Compose check. It creates a randomly named project and removes only its own containers and volumes on exit. The manual walkthrough below lets you inspect the results at each step.

## RabbitMQ exercise with Docker Compose

Use a local Docker installation with Compose v2 and a POSIX shell. The following commands use a new, private Compose project. The broker has no published host ports. Use one fresh password per project and keep it for the life of the broker volume.

```sh
export LAB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(20))')"
docker compose -p review-demo build worker
docker compose -p review-demo run --rm smoke
docker compose -p review-demo up -d worker
docker compose -p review-demo run --rm send
docker compose -p review-demo logs worker
docker compose -p review-demo down
```

Run the smoke test before starting the worker. It requires empty queues with no active consumers. It publishes six samples, one duplicate and one malformed event. It checks six stored cases and one dead letter. A successful smoke test prints a confirmation. The normal worker writes to a persistent SQLite volume. The smoke test uses a separate in-memory database.

The publisher requests confirms. The worker acknowledges after the SQLite commit. If a crash occurs between commit and acknowledgement, an identical redelivery can reuse the existing result. Invalid messages go to `bankflow.rejected`. An unexpected storage failure exits the worker without acknowledging the message. Inspect the worker logs and storage before restarting. Compose limits automatic restarts. The lab uses one consumer and has no multi-node failover.

The down command retains volumes. Reuse the original shell password when restarting that project. To discard **only this lab’s** stored data after the exercise, use `docker compose -p review-demo down -v`. This deletes the demo queues and case database.

## Local Kubernetes and Terraform exercise

Use a disposable kind cluster on a development machine with Docker, kind, kubectl and Terraform 1.5 or later. The Terraform provider targets the named local context in ~/.kube/config. This exercise runs the offline Python batch in a Kubernetes Job. The RabbitMQ exercise runs separately in Compose.

```sh
docker build -t bankflow-review:lab .
kind create cluster --name bankflow-lab
kind load docker-image bankflow-review:lab --name bankflow-lab
kubectl --context kind-bankflow-lab apply --dry-run=server -f infra/job.json
terraform -chdir=infra init
terraform -chdir=infra validate
terraform -chdir=infra plan -out=review.tfplan
terraform -chdir=infra apply review.tfplan
kubectl --context kind-bankflow-lab wait --for=condition=complete job/bankflow-review --timeout=150s
kubectl --context kind-bankflow-lab logs job/bankflow-review
```

Review the plan before applying. Expect one Job in the default namespace. Inspect the logs for the same six decisions as the offline run. The image stays local. Job results exist in the logs and its in-memory database ends with the process. Keep state, plan files and credentials out of source control.

When finished with this new disposable cluster, remove the managed Job before deleting the cluster. Skip cluster deletion if you added any unrelated work to it.

```sh
terraform -chdir=infra destroy
kind delete cluster --name bankflow-lab
```
