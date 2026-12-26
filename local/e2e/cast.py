"""The people of a run and what they have made so far."""

import stack
from keycloak import Person
from stack import ask


class Cast:
    """Ana runs an organization, Bor joins it, Eva runs another one."""

    def __init__(self):
        admin = [stack.setting("keycloak", f"PLATFORM_ADMIN_{name}") for name in ("USERNAME", "EMAIL", "PASSWORD")]
        self.platform = Person("platform admin", *admin)
        self.ana, self.bor, self.eva = Person("ana"), Person("bor"), Person("eva")
        self.organization = self.evas = None

    def do(self, person, service, method, path, **more):
        """A call of one of them in Ana's organization."""
        return ask(service, method, path, person.token(self.organization), **more)
