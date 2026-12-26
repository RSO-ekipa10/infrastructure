"""The checks of the end-to-end run: flows.py [step ...], all without a name. run.sh starts what they need."""

import sys

import market
import organization
import signing_in
import takeovers
from cast import Cast
from report import Report

# Each with the steps whose results it goes on from.
STEPS = {
    "platform-admin": (organization.platform_admin, []),
    "sign-up": (organization.sign_up, []),
    "google": (signing_in.google, []),
    "password-reset": (signing_in.password_reset, []),
    "linking": (takeovers.linking, []),
    "squatted-address": (takeovers.squatted_address, []),
    "squatted-name": (takeovers.squatted_name, []),
    "changed-address": (takeovers.changed_address, []),
    "unproven-address": (takeovers.unproven_address, []),
    "admin-address": (takeovers.admin_address, []),
    "organizations": (organization.organizations, ["sign-up"]),
    "deposits": (market.deposits, ["organizations"]),
    "trading": (market.trading, ["deposits"]),
    "sharing": (market.sharing, ["trading"]),
    "withdrawals": (market.withdrawals, ["trading"]),
    "settlement": (market.settlement, ["withdrawals"]),
    "suspension": (market.suspension, ["platform-admin", "trading"]),
    # Last: it looks at what all the others have left behind.
    "books": (market.books, ["sharing", "settlement", "suspension"]),
}


def with_needs(names):
    """The steps to run for these, in their order."""
    wanted = set(names)
    for name in reversed(STEPS):
        if name in wanted:
            wanted.update(STEPS[name][1])
    return [name for name in STEPS if name in wanted]


def main(named):
    if not set(named) <= set(STEPS):
        sys.exit(f"the steps are: {', '.join(STEPS)}")
    report, cast = Report(), Cast()
    for name in with_needs(named or STEPS):
        step, needs = STEPS[name]
        report.run(name, lambda step=step: step(report, cast), needs)
    return 0 if report.table() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
