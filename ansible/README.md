# The development machine

An Ansible playbook for `localhost` that installs the command-line tools of the project at one set of versions, so two
machines have the same ones. It deploys nothing: the cluster gets its software from Argo CD.

| Tag | What | From |
|---|---|---|
| `tools` | Node.js with npm, Helm, kubeconform, Terraform, kubectl | the vendor's download, checked against its SHA-256 list, into `/opt/chance-tools/<tool>/<version>` with links in `/usr/local/bin` |
| `docker` | Docker Engine, the CLI, containerd, buildx, the compose plugin | Docker's apt repository |
| `azure` | Azure CLI | Microsoft's apt repository |
| `versions` | shows what is on the `PATH` and where it differs; installs nothing | |

Debian or Ubuntu, in WSL too, on x86_64 or arm64, with Python 3.12 or newer, `python3-apt` and `python3-debian` (a normal
Ubuntu has both). The GitHub CLI is not in here.

## Run it

```bash
cd infrastructure/ansible
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
source .venv/bin/activate

ansible-playbook site.yml --check --diff --ask-become-pass     # what would change
ansible-playbook site.yml --ask-become-pass
```

`--tags tools,docker` or `--skip-tags docker` picks parts, the latter for WSL with Docker Desktop. `--tags versions` needs
no password.

- **A second run changes nothing.** A tool whose version is there is not downloaded again, and a link that is right stays.
- **It takes nothing over.** Where `/usr/local/bin` has a program of the same name that is no link, both the dry run and
  the real one stop and name it. A link is pointed to the new version, whoever made it.
- **It removes nothing.** Older versions stay in `/opt/chance-tools`, so going back is the old number and another run.
  When Ubuntu's own `docker.io` is in the way, apt says so and stops.
- **You are not put into the group `docker`,** which is as good as root. Without it, Docker takes `sudo`.

## Versions

All are in [`vars/versions.yml`](vars/versions.yml), next to where each is decided: Node.js follows the Dockerfiles of the
services, Helm and kubeconform the shared pipeline, Terraform `terraform.yml`. Change them there first. Docker and the
Azure CLI hold a major version only, because `apt upgrade` updates them with everything else.

The keys of the two apt repositories are in [`files/`](files/), so a run trusts no key it has just fetched. Their
fingerprints, to compare with the vendors' pages when one is replaced (`gpg --show-keys --with-fingerprint files/*.asc`):

- Docker: `9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88`
- Microsoft: `BC52 8686 B50D 79E3 39D3 721C EB3E 94AD BE12 29CF`

## Checks

```bash
ansible-playbook site.yml --syntax-check
ansible-lint                                 # profile production
```

So far only the dry run has been tried, on a fresh Ubuntu 24.04 (x86_64).
