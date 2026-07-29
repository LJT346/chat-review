# Security

This repository is a sanitized review snapshot.

- Never commit `.env`, API keys, database passwords, uploaded corpus files, user
  assets, generated exports or production database files.
- Report suspected credential exposure privately to the repository owner.
- Do not deploy this application directly to the public internet. The current
  user identifier is not authentication.
- Rotate a credential immediately if it appears in a commit, issue, log, screenshot
  or chat message.

The example configuration intentionally uses offline providers and empty credential
fields.
