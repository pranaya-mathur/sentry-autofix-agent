# GitHub App setup

## Create the app

1. GitHub → Settings → Developer settings → GitHub Apps → New.
2. Permissions:
   - Repository metadata: Read
   - Contents: Read & write
   - Pull requests: Read & write
   - (Optional) Administration: **no**
   - Secrets / Workflows / Deployments: **no**
3. Install on a dedicated **test** repository only.
4. Note App ID, Installation ID, and download the private key.

## Environment

```bash
GITHUB_APP_ID=...
GITHUB_INSTALLATION_ID=...
GITHUB_PRIVATE_KEY_PATH=/secure/path/app.pem
GITHUB_API_BASE_URL=https://api.github.com
LIVE_EXECUTION_AUTHORIZED=true
EXECUTION_MODE=LIVE
```

## Branch protection prerequisite

Before LIVE publication the publisher checks that the target branch requires pull request reviews and does not allow force pushes. Configure this manually in the repository settings. The agent never modifies protection rules and never merges.
