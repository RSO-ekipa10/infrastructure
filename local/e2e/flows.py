"""The checks of the end-to-end run: flows.py [step ...], all without a name. run.sh starts what they need."""

import sys

import organization
from cast import Cast
from report import Report

# Each with the steps whose results it goes on from.
STEPS = {
    "platform-admin": (organization.platform_admin, []),
    "sign-up": (organization.sign_up, []),
    "organizations": (organization.organizations, ["sign-up"]),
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
