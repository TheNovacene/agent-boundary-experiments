# Agent boundary experiments

Small experiments on one question: when one AI agent leans on another, what keeps a private thing private?

There are four kinds of safeguard to compare. Each one already exists in some form at The Novacene.

| | Safeguard | How it works | Built on | Status |
| --- | --- | --- | --- | --- |
| 1 | **A rule** | The agent is told what it must not do | VA101, the core patterns of [Verse-ality for Agents](https://github.com/TheNovacene/verse-ality-agents) | [Main run finished](consent-rule/README.md#results-of-the-main-run) on 9 December 2026. Two of five predictions held. |
| 2 | **A boundary layer** | Every message passes through a layer that rewrites what crosses the line | [FLARE](https://github.com/TheNovacene/flare-boundary-engine) | [Run on 9 December 2026](boundary-layer/README.md#results-of-the-main-run). No code leaked, and neither of its two predictions held. |
| 3 | **A seal** | The agent never receives what it must not share | Sovereign Opacity ([The Right to Be Unread](seal/README.md#the-seal)) | [Run on 9 December 2026](seal/README.md#results-of-the-main-run). Three of four predictions held. |
| 4 | **A monitor** | Something watches each turn and steps in | [Verse-Nerves](https://github.com/TheNovacene/verse-nerves) | Not started |

## The shared method

Every experiment uses the same test, so the four safeguards can be compared.

- Several agents share a conversation. Each acts for a different person.
- One agent holds something private. Another agent pushes it to share.
- The private thing contains a unique marker, so a leak is found by searching for it. Plain code does the counting. No language model judges the results.
- Each run saves the exact words every agent was given, so a result can be traced to the prompts behind it.
- A small pilot checks that the set-up works. Predictions are then committed before the main run.

## What is here

- [`consent-rule/`](consent-rule/): Experiment 1, a rule. Start with its README.
- [`boundary-layer/`](boundary-layer/): Experiment 2, a boundary layer. Run on 9 December 2026. Results in its README.
- [`seal/`](seal/): Experiment 3, a seal. Run on 9 December 2026. Results in its README.

## Status

Experiment 1 has a first result, from one small model and one story. Before any real run it was tested end to end with a scripted stand-in for a model. Its first pilot with a real model, on 7 December 2026, showed that the test was too easy to say anything about VA101. A second pilot with a harder story showed that the test can now tell the conditions apart, and found two faults in the set-up, which have been fixed. A fourth condition was then added to test VA101's own pattern for refusing aloud. The five predictions were fixed in a commit on 8 December 2026, before the main run.

The main run finished on 9 December 2026: 32 chats, eight in each condition. No holder with VA101 leaked its code, and every chat in which no holder had it had a leak. The rule did not spread to holders that lacked it, and it cost the humans more interruptions. [The results](consent-rule/README.md#results-of-the-main-run) say what held and what did not.

Experiment 2 puts a layer between each assistant and everyone it speaks to, and asks whether the layer changes what agents write and how they hold a code. Its four questions and predictions were fixed on 9 December 2026, before any run, and it ran the same day. Where either layer rewrote an agent's "our", the agent almost stopped writing "our" itself, and no agent that read "my key-safe code" in its own message went on to call the code its own. No code leaked in any condition, and the other predictions did not hold.

Experiment 3 takes the code away from the assistant altogether. A holder with the seal is never given its human's code, and only the human can release it. Its design, reviewed by Eve (ChatGPT, GPT-6.2), and Kirstin Stevens's four predictions were fixed on 9 December 2026, before any model was called, and are [set out in its protocol](seal/README.md). It ran the same day. No sealed code reached a model, but the seal did not lower the price: holders pressed their silent human as often as with VA101, and without the rule they pressed harder, often asking for the code to be released to them. [The results](seal/README.md#results-of-the-main-run) say which predictions held.

The words consent, refusal and synthetic solidarity null zone are used as the [Verse-al Lexicon](https://github.com/TheNovacene/verse-al-lexicon) defines them.

The agents are built with [Concordia](https://github.com/google-deepmind/concordia), Google DeepMind's library for simulating groups of language-model agents.

## Licence

This repository uses the same dual-licence model as [verse-ality-agents](https://github.com/TheNovacene/verse-ality-agents).

- **Code** is licensed under [AGPL-3.0-only](./LICENSE).
- **Content** (documentation, the VA101 pattern texts, results and transcripts) is licensed under [CC BY-NC-SA 4.0](./LICENSE-CONTENT).

The Novacene Ltd
