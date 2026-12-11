I want to find out whether a coding model can do useful work on a prompt while the prompt is still being typed, so that the wait after the person presses Enter gets shorter without the code getting worse. I have results on a hosted model and on a small local model. I need you to run the part that is only possible with direct control of a model's KV cache: weaving the typed words into the model's own reasoning as one stream, on a strong open-weight model, on GPUs.

Two files are attached: `kvstream_gpu.py` (the experiment harness, PyTorch + Hugging Face transformers) and `tasks.py` (the tasks and their hidden checks). Keep them at `experiments/kvstream_gpu.py` and `ide/bench/tasks.py`; the harness imports the tasks by that relative path.

## What is known so far

The idea: a prompt is the person's chain of thought, typed over one to three minutes. An agent normally does nothing until Enter. That typing time is free compute.

On a hosted model (Claude Opus 5.5, low effort), I cannot touch the cache, so the typed words are delivered as the results of a `listen` tool between the model's turns. Findings, one run per cell, tasks and checks written by me:

- Only taking the prompt in early, or letting the model think ahead about it, did not shorten the wait. The first turn after Enter took as long as a cold start.
- Searching and reading the repository while the person types did shorten it: 15.7 s to 10.2 s on small changes, same checks passed.
- Also drafting the edits before Enter, into a private draft that is checked against the full request at Enter, shortened it most. On changes to Linux, React, Electron and QuantLib (twelve tasks, QuantLib results compiled and run): 19.6 s cold, 6.5 s live, 3.9 s when the person pauses 2.5 s before Enter. Same checks passed. Cost about 1.2 to 2 times.
- It only helps when the request says what and where early. A vague request gains nothing: the model searches through the typing time and commits to nothing.
- On small single-file tasks written from scratch, the hosted model never drafted before Enter when drafting was optional.

On a small local model (Qwen2.5-Coder-7B, 4-bit, MLX on a laptop), five single-file Python tasks, 56 hidden checks:

- `cold`: whole prompt read at Enter. 36/56, first token 1.5 to 2.7 s after Enter.
- `stream`: each typed word pushed into the KV cache as it is typed, no generation. 36/56 with identical output text, first token 0.4 to 0.75 s. So it is free and correct, and saves only the reading time.
- `think`: as stream, and every ~60 words the model writes itself a short note into the same cache. 10/56. It committed to early guesses, or wrote "let's write the file" and stopped.

So the open questions are whether the `think` collapse is a weakness of a 7B model or of the method, and whether a reasoning model whose thinking is interleaved with the typed words, in one cache, finishes sooner after Enter at the same quality. On the hosted model the interleaving is only approximate: the words arrive between whole turns, never inside the reasoning.

The closest prior work I found is "Speculative Interaction Agents" (UC Berkeley, arXiv 2605.13360): it acts on partial speech with tool calls and holds unsafe tools until the input is final. I found nothing for typed coding prompts or for drafting code before the input ends. Please check this yourself and tell me if I missed something.

## What to run

Typing is simulated at a steady rate (130 words a minute by default). Nothing sleeps: each step's compute time is measured and compared with the time the typing of those words would have taken. Decoding is greedy.

**Phase 1: repeat the three ways on a strong model.** Run the harness as it is on the best open-weight coding chat model that fits your GPUs (Qwen2.5-Coder-32B-Instruct is the default; use a stronger one if you have it, and say which). Also run Qwen2.5-Coder-7B-Instruct at full precision as the link to my earlier numbers. Use the five single-file tasks the harness runs by default (expenses, mdlite, shortener, streaks, ledger: 56 hidden checks). The other three in `TASKS` are multi-file projects the harness cannot score; leave them out. Report per task and way: checks passed, first token after Enter, done after Enter. Confirm `stream` writes the same text as `cold`; if it does not, find out why before going on.

**Phase 2: typed words woven into the model's own reasoning.** This is the main experiment, and it is the thing I cannot do on a hosted model. Use a reasoning model, one that writes a block of thinking before its answer: DeepSeek-R1-Distill-Qwen-32B or QwQ-32B fit one GPU; use full DeepSeek-R1 or something newer if you have the memory, and say which. The harness needs changing for these models (the thinking block, and their recommended sampling settings; if you sample, run several seeds).

The design: the model's thinking block is opened before the first word is typed and stays open. The model generates thinking tokens. Whenever the person has typed more words, generation is stopped at the next sentence end, the new words are appended into the same token stream inside the thinking block, marked plainly (for example a line `[they typed: ...]`), and generation goes on from there. There are no separate turns. When Enter comes, a line saying the request is complete is appended, and the model finishes thinking and writes the answer. So the person's words and the model's reasoning are one sequence in one cache.

Compare three ways on the same reasoning model:

- `cold`: the whole prompt at Enter; it thinks, then answers.
- `stream`: words pushed into the cache while typing, no generation; it thinks and answers after Enter.
- `weave`: as described above.

The wait is the time from Enter until the answer is complete, and I also want it split: thinking tokens after Enter, answer tokens after Enter. The hope is that `weave` moves most of the thinking before Enter. The risks I expect, so look for them: the model treats the injected words as its own and stops listening; it commits to an early guess and does not revise when the request changes late (several tasks contain a change of mind: report those separately); it closes the thinking block and answers before Enter; it thinks everything again from the start after Enter, so nothing is saved.

A model generates far faster than a person types, so it needs a rule for when to stop and wait. Try at least: a fixed budget of thinking tokens per typed word; and thinking only at sentence or clause ends of the typed text. Report how many thinking tokens were written before Enter and how many of them the answer appears to have used.

The injected-words format is out of distribution for any existing model. Try at most three formats (inside the thinking block as above; the user turn left open with thinking between fragments; separate short turns as `think` does), and report all three.

**Phase 3: draft before Enter.** Add to the best Phase 2 way: at one or more points while typing (try after 50% and 75% of the words, and at a simulated 2.5 s pause before Enter) the model writes the complete file as a draft into the same stream. At Enter it must answer with either a line saying the draft stands, or the smallest set of search-and-replace edits that makes the draft match the full request. The harness applies the edits; the result is scored by the same hidden checks. A draft that is still being written when the next one is due, or at Enter, counts as late and must be reported, not hidden. Also run this on the non-reasoning model from Phase 1, to see whether the reasoning matters.

**Phase 4, only if Phase 2 or 3 shows a real gain or a clear reason it fails for lack of training: train for it.** Fine-tune (LoRA is enough) on woven sequences: the request cut at several points, reasoning that takes in each new piece and revises, and the final answer. Build the training tasks from a public source of Python problems with tests, reworded as thinking aloud, and keep every task in `tasks.py` out of training. Compare the tuned model with the untuned one on the same measures.

## What counts as a result

- The comparison that matters is `cold` against each other way with the same model, same tasks, same decoding. Wait after Enter, and checks passed, together. A shorter wait with fewer checks passed is not a win.
- Report the extra compute: tokens generated and GPU seconds before Enter, as a multiple of `cold`.
- Greedy decoding gives one answer per setting, so get spread another way: three typing speeds (100, 130, 160 words a minute) and the draft points above. Give ranges, not single numbers.
- The tasks are small and written by the same person who wrote the checks. If you add tasks, say where they came from and report them separately from mine.
- I expect some of this to fail. A clear negative result is as useful to me as a positive one. Do not tune a prompt on the same tasks you report on without saying so.

## What I want back

A short report: one table per phase, then what you conclude and how sure you are, then what did not work. Mark which numbers you measured and which you inferred. Include the model, GPU, precision, library versions, and the code for anything you added, so I can rerun it.

Stop and ask me before Phase 4, and before anything that would use more than a few GPU hours.
