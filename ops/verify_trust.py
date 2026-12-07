"""One complete S02–S07 acceptance run in the guarded disposable project."""

import verify_accounts as qa

if __name__ == "__main__":
    qa.COMPOSE += ["-f", "compose.notifications-test.yaml"]
    qa.ENV.update(NOTIFICATION_QA="1", TRUST_QA="1")
    qa.verify()
