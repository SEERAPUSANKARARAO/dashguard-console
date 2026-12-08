# DashGuard Console

Read-only web viewer for **DashGuard Bench** (Innodata AI Hackathon 2026, Track 2, Visual Task Factory):
synthetic operations dashboards with one planted integrity fault, or none, and the saved results of the models
that were asked to find it.

It serves the two frozen datasets (standard tier: 296 tasks; hard tier: 151 tasks) and the model results from the
main repository. The answer key of each task stays hidden until you reveal it. The app makes no model calls, needs no
API key and cannot change any data.

Source code, run instructions, tests and the technical explanation:
https://github.com/SEERAPUSANKARARAO/dashguard-bench

## Test the whole project

This repository is only the viewer. The complete pipeline (build, validation, mutation test, model evaluation,
report), the 864 tests and the run book are in the main repository:
https://github.com/SEERAPUSANKARARAO/dashguard-bench. Start at its README, section "Quick start": the Docker demo
needs no API key and no model.

## Run this viewer yourself

```bash
docker build -t dashguard-console .
docker run --rm -p 8765:7860 dashguard-console      # then open http://127.0.0.1:8765/
```

The container listens on `$PORT` (default 7860). This repository holds only the viewer and the two datasets, all
copied from the main repository; nothing here is private.
