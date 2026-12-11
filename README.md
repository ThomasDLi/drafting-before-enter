# Drafting Before Enter
go read [this article](https://thomasli.dev/drafting-before-enter)!! `index.html` in this repo is the page the article lives on.

## No I don't want to read your article I hate you

TL;DR: Coding agents sit idle while you type prompt right now, then spend 20 to 35 seconds searching your repo and writing edits after you press Enter. I view this as very inefficient, and this project has the agent start while you are still typing: it hears the prompt as it is written, searches and reads the code, and drafts the edits in memory. Enter just writes the draft to disk.

- On twelve changes to Linux, React, Electron and QuantLib, the average wait after Enter went from 19.6 s to 6.5 s, with the same model, the same tools and every check still passing.
- It costs 1.2 to 2 times as much per request, about 2 to 5 cents more.
- It only helps when the prompt says what to change and where early on. A vague prompt gets the same result at the same speed as before.
- It runs on an ordinary hosted model with no training. The typed words reach the model as tool results.
- Feeding the prompt into a local model's cache or reasoning as it is typed did not work: it either lost quality or saved nothing.

The code behind it is here too. It is pulled out of a larger project as-is, so treat it as research code: the paths match the original layout and nothing has been packaged.

## What is where

| Path | What it is |
|---|---|
| `spotter/live.py` | The live engine: hears the prompt through a `listen` tool, searches and reads, keeps drafted edits in memory, writes them at Enter. |
| `spotter/stream.py`, `agent.py`, `core.py` | Helpers the engine and the scripts import (pricing, the API client). |
| `spotter/chat.html` | A small chat page for the engine. |
| `ide/extension/media/live.js` | The client the VS Code panel uses to talk to the engine. |
| `experiments/repos.py` | Cold, explore and draft on Linux, React, Electron and QuantLib (simulated typing clock). |
| `experiments/livebench.py` | The same tasks typed in real time through the engine. |
| `experiments/cc.py` | The Claude Code baseline. |
| `experiments/quantcheck.py` | Compiles and runs the QuantLib results against hidden programs. |
| `experiments/explore.py`, `interleave.py` | The earlier stages: search-only, and listen-only. |
| `experiments/kvstream.py`, `kvstream_gpu.py` | The local-model experiments (MLX and PyTorch). |
| `experiments/QUADRILLION-PROMPT.md` | The brief for the GPU run. |
| `ide/bench/tasks.py` | The small Python tasks and their hidden checks. |
| `ide/bench/results/` | Saved numbers and diffs from the runs in the article. |

## Running it

You need Python 3, the `anthropic` package, and `ANTHROPIC_API_KEY` in your environment. The repository benchmarks expect shallow clones of the target projects under `.repos/` (`linux`, `react`, `electron`, `quantlib`).

Not included: the HTTP server that exposes the engine as `/live/*` and the rest of the VS Code extension. Both belong to the larger project and will follow with the full write-up.

## Notes on the results

- Whole copies of third-party source files were removed from the result files; the diffs are kept.
- The GPU results in the article were run by an outside agent and its raw files are not here.
- One run per task unless the article says otherwise.
