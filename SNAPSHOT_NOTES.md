# Public snapshot notes

This repository is a review-oriented export rather than a mirror of the original
private repository.

Changes made while preparing the snapshot:

- started a new Git history so previously committed credentials are not published
- replaced the environment template with offline-safe defaults and empty secrets
- excluded uploaded business documents, databases, assets, exports, internal PDFs,
  requirement documents, screenshots and an unused prototype page
- replaced organization-specific example text with neutral test data
- added responsible-use, security and known-limitations documentation
- removed the fallback that could reuse a chat-model API key for an embedding provider
- added tests covering chat-model and embedding credential separation

The application architecture and active source directories remain available for
review. Findings that depend on removed business data or private deployment history
must be validated in the private environment.
