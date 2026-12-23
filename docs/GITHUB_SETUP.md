# GitHub repository setup

Suggested repository name `ai-video-factory`.

Description

> Local-first Python studio for planning, composing and exporting narrated illustrated videos with ComfyUI and FFmpeg.

Suggested topics

`ai-video`, `comfyui`, `stable-diffusion`, `flux`, `streamlit`, `python`, `ffmpeg`, `text-to-speech`, `video-production`, `local-ai`

## Publish after review

Review the security and licensing notes and confirm you own the original code and artwork. Create a new empty GitHub repository when ready. Do not upload the original working directory.

From the public copy in PowerShell

```powershell
git init -b main
git status --short
git add .
git diff --cached --stat
git diff --cached
git commit -m "Initial open-source release"
git remote add origin https://github.com/YOUR-USERNAME/ai-video-factory.git
git push -u origin main
```

If Git is already initialized, omit `git init`. Set the description and topics in the repository About panel. Enable private vulnerability reporting in Settings if available. The final push makes the repository public if you created it as public. Apply to the [Codex for Open Source program](https://openai.com/form/codex-for-oss/) with the actual repository URL and accurate maintenance evidence.
