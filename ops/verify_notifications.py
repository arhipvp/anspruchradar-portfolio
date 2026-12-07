"""One full S02–S06 run, with actual worker/SMTP failures and recovered regression."""

import verify_accounts as qa

if __name__ == "__main__":
    qa.COMPOSE += ["-f", "compose.notifications-test.yaml"]
    qa.ENV["NOTIFICATION_QA"] = "1"
    qa.verify()
