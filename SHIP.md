# How to ship this project

Nothing on this page has been run yet. These are the exact commands to
create the GitHub repo and push, for when the owner says go.

Prerequisites (already true on this machine): `git` is installed, the
`gh` CLI is installed and logged in as Rifkiend.

## 1. Go to the project folder

```bash
cd ~/workspace/creaiworld/confidence-agent
```

## 2. Check what will be committed

```bash
git status
```

`output/`, `__pycache__/`, `*.pyc` and `*.zip` are ignored by `.gitignore`
and must not appear in the list. If anything unexpected shows up, stop
and look before continuing.

## 3. Create the repo and push

```bash
git init
git add -A
git commit -m "v1: confidence-gated automation agent"
gh repo create Rifkiend/confidence-agent --public --source=. --push
```

That one command creates the repo `Rifkiend/confidence-agent` on GitHub,
adds it as the remote, and pushes the `main` branch.

## 4. Check it landed

```bash
gh repo view Rifkiend/confidence-agent
```

## If `gh repo create` fails

Create the repo by hand instead, then push:

```bash
git remote add origin https://github.com/Rifkiend/confidence-agent.git
git branch -M main
git push -u origin main
```

## Notes

- The repo is public in the commands above. For a private repo, use
  `--private` instead of `--public` in step 3.
- The demo data is dummy only (fake names, fake amounts, fake codes).
  Nothing in this project touches a real system, a real company, or
  the network.
