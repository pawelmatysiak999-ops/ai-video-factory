# Public release audit

## Scope

The release contains the application modules, tests, original generated illustrations, a reproducible drawing script and documentation. Private production projects, user-supplied reference images, local environments, downloaded models, third-party custom-node copies, logs and experimental media were excluded.

The source repository had no reachable commits or reflog entries at inspection. The public directory was initialized as a separate Git repository without copying the source Git object database. Unreachable objects in the original repository may still contain private data and must never be copied into the public repository.

## Checks performed

- Python 3.12 unittest suite passed, 20 tests.
- Synthetic audio and original artwork were exported to a 1080p H.264/AAC MP4 and decoded successfully.
- Streamlit project settings and mock ComfyUI contracts were exercised in tests.
- Public files were reviewed for private paths and credentials using `scripts/audit_public.py`.
- Local API calls now disable proxy use and redirects.
- FFmpeg export uses a working directory and relative paths to avoid failures when parent paths contain special characters.
- Original user reference images were replaced with reproducible programmatic illustrations.

## Remaining checks

Real GPU inference, external model downloads, installed Windows speech voices and a full-length production export were not validated in this release audit. Test these with your own trusted installations before claiming support for a particular configuration.

Pattern scanning cannot prove the absence of all secrets or establish copyright ownership. Review the staged diff and confirm rights to the original code before publication. No public remote was configured and nothing was pushed.
