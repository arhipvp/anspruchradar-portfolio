"""S02–S08 superset in the same guarded disposable QA project."""

import verify_accounts as qa


if __name__ == "__main__":
    qa.COMPOSE += ["-f", "compose.notifications-test.yaml"]
    qa.ENV.update(NOTIFICATION_QA="1", TRUST_QA="1", MEASUREMENT_QA="1")
    qa.verify()
